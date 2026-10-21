from datetime import datetime

from fastapi.testclient import TestClient

import backend.main as main
import backend.whatsapp_webhook as whatsapp_webhook


class FakeCursor:
    def __init__(self, leads=None, fail_message_insert=False):
        self.leads = leads or {}
        self.assignments = {}
        self.records = []
        self.result = None
        self.rows = []
        self.next_lead_id = 100
        self.next_assignment_id = 200
        self.fail_message_insert = fail_message_insert

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, query, params=None):
        if "regexp_replace(trim(phone)" in query:
            phone = params["phone"]
            self.result = (self.leads[phone],) if phone in self.leads else None
        elif "FROM public.market_sources" in query:
            self.result = (4,)
        elif "INSERT INTO public.leads" in query:
            lead_id = self.next_lead_id
            self.next_lead_id += 1
            self.records.append(("lead", params | {"lead_id": lead_id}))
            self.result = (lead_id,)
        elif "SELECT user_id" in query and "FROM public.users" in query:
            self.rows = [(7,), (8,)]
        elif "SELECT la.user_id" in query:
            self.result = (self.assignments.get(params["lead_id"]),)
            if self.result[0] is None:
                self.result = None
        elif "nextval('public.lead_arrival_rotation_seq')" in query:
            self.result = (1,)
        elif "nextval('public.lead_assignments_id_seq')" in query:
            self.result = (self.next_assignment_id,)
            self.next_assignment_id += 1
        elif "INSERT INTO public.lead_assignments" in query:
            self.records.append(("assignment", params))
            self.assignments[params["lead_id"]] = params["user_id"]
        elif "INSERT INTO public.notification_table" in query:
            self.records.append(("notification", params))
        elif "INSERT INTO public.lead_messages" in query:
            if self.fail_message_insert:
                raise RuntimeError("message insert failed")
            self.records.append(("message", params))

    def fetchone(self):
        if self.result is not None:
            result, self.result = self.result, None
            return result
        if self.rows:
            return self.rows.pop(0)
        return None

    def fetchall(self):
        rows, self.rows = self.rows, []
        return rows


class FakeConnection:
    def __init__(self, cursor):
        self.cursor_instance = cursor
        self.commits = 0
        self.rollbacks = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def cursor(self):
        return self.cursor_instance

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def payload(phone="919876543210", text="Hello CRM", timestamp="1725559200"):
    return {
        "object": "whatsapp_business_account",
        "entry": [{"changes": [{
            "field": "messages",
            "value": {
                "contacts": [{
                    "profile": {"name": "Test Customer"},
                    "wa_id": phone.lstrip("+"),
                }],
                "messages": [{
                    "from": phone,
                    "id": "wamid.message-1",
                    "timestamp": timestamp,
                    "type": "text",
                    "text": {"body": text},
                }],
            },
        }]}],
    }


def install_connection(monkeypatch, cursor):
    connection = FakeConnection(cursor)
    monkeypatch.setattr(
        whatsapp_webhook, "_database_connection", lambda: connection)
    return connection


def test_whatsapp_webhook_verification(monkeypatch):
    monkeypatch.setenv("WHATSAPP_WEBHOOK_VERIFY_TOKEN", "whatsapp-test-token")
    response = TestClient(main.app).get(
        "/webhooks/whatsapp",
        params={"hub.mode": "subscribe", "hub.verify_token": "whatsapp-test-token",
                "hub.challenge": "challenge-123"},
    )
    assert response.status_code == 200
    assert response.text == "challenge-123"


def test_new_number_creates_lead_assignment_notification_and_message(monkeypatch):
    cursor = FakeCursor()
    connection = install_connection(monkeypatch, cursor)
    response = TestClient(main.app).post("/webhooks/whatsapp", json=payload())
    assert response.status_code == 200
    assert response.json()["stored_messages"] == 1
    assert [kind for kind, _ in cursor.records] == [
        "lead", "assignment", "notification", "message"]
    lead = next(params for kind, params in cursor.records if kind == "lead")
    message = next(params for kind,
                   params in cursor.records if kind == "message")
    assert lead["phone"] == "919876543210"
    assert lead["message"] == "Hello CRM"
    assert message["messages"] == "Hello CRM"
    assert message["message_lead_id"] == lead["lead_id"]
    assert message["message_sales_person_id"] == 7
    assert message["message_datetime"] == datetime(2024, 9, 5, 18, 0)
    assert connection.commits == 1
    assert connection.rollbacks == 0


def test_existing_number_reuses_lead_without_second_assignment(monkeypatch):
    cursor = FakeCursor(leads={"919876543210": 42})
    cursor.assignments[42] = 9
    connection = install_connection(monkeypatch, cursor)
    response = TestClient(main.app).post(
        "/webhooks/whatsapp", json=payload(phone="+919876543210"))
    assert response.status_code == 200
    assert [kind for kind, _ in cursor.records] == ["message"]
    assert cursor.records[0][1]["message_lead_id"] == 42
    assert cursor.records[0][1]["message_sales_person_id"] == 9
    assert connection.commits == 1


def test_different_country_code_does_not_match(monkeypatch):
    cursor = FakeCursor(leads={"919876543210": 42})
    install_connection(monkeypatch, cursor)
    response = TestClient(main.app).post(
        "/webhooks/whatsapp", json=payload(phone="+149876543210"))
    assert response.status_code == 200
    assert [kind for kind, _ in cursor.records] == [
        "lead", "assignment", "notification", "message"]


def test_invalid_phone_does_not_create_lead_or_message(monkeypatch):
    cursor = FakeCursor()
    connection = install_connection(monkeypatch, cursor)
    response = TestClient(main.app).post(
        "/webhooks/whatsapp", json=payload(phone="9876543210"))
    assert response.status_code == 200
    assert response.json()["stored_messages"] == 0
    assert cursor.records == []
    assert connection.commits == 1


def test_non_message_event_does_not_write(monkeypatch):
    cursor = FakeCursor()
    install_connection(monkeypatch, cursor)
    response = TestClient(main.app).post(
        "/webhooks/whatsapp",
        json={"entry": [{"changes": [{"field": "statuses", "value": {}}]}]},
    )
    assert response.status_code == 200
    assert cursor.records == []


def test_malformed_payload_behavior_is_unchanged():
    response = TestClient(main.app).post(
        "/webhooks/whatsapp",
        content='{"entry":',
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 400
    assert response.json() == {
        "detail": "Invalid WhatsApp webhook JSON payload"}


def test_non_object_payload_behavior_is_unchanged():
    response = TestClient(main.app).post("/webhooks/whatsapp", json=[])
    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid WhatsApp webhook payload"}


def test_message_failure_rolls_back_new_lead_and_assignment(monkeypatch):
    cursor = FakeCursor(fail_message_insert=True)
    connection = install_connection(monkeypatch, cursor)

    response = TestClient(main.app).post(
        "/webhooks/whatsapp", json=payload()
    )

    assert response.status_code == 500
    assert connection.commits == 0
    assert connection.rollbacks == 1
    assert [kind for kind, _ in cursor.records] == [
        "lead", "assignment", "notification"
    ]
