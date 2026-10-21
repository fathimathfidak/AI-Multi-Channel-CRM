from datetime import datetime

from fastapi.testclient import TestClient

import backend.auth as auth
import backend.main as main
import backend.staff as staff


BM = {
    "user_id": 20,
    "first_name": "Fathima",
    "last_name": "Manager",
    "email": "manager@example.com",
    "phone": None,
    "user_type_id": 2,
    "status": 1,
}
SALES = {
    "user_id": 22,
    "first_name": "Aisha",
    "last_name": "Agent",
    "email": "aisha@example.com",
    "phone": "+15550000001",
    "user_type_id": 3,
    "status": 1,
}
LEAD = {
    "lead_id": 101,
    "company": "Acme",
    "name": "A Lead",
    "email": "lead@example.com",
    "phone": None,
    "source": "Meta Ads",
    "message": None,
    "campaign_id": None,
    "location": None,
    "priority_id": 1,
    "market_source_id": 1,
    "source_name": "Meta Ads",
    "priority_name": "HOT",
    "created_at": datetime(2026, 9, 15, 10, 0),
    "updated_at": datetime(2026, 9, 15, 10, 0),
}


class Result:
    def __init__(self, rows=None, row=None, scalar=None):
        self.rows = rows or []
        self.row = row
        self.scalar = scalar

    def scalar_one(self):
        return self.scalar

    def first(self):
        return self.row or (self.rows[0] if self.rows else None)

    def mappings(self):
        return self

    def all(self):
        return self.rows


class StaffConnection:
    def __init__(self, allowed_sales_person=22, message_rows=None):
        self.allowed_sales_person = allowed_sales_person
        self.message_rows = message_rows

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement, parameters=None):
        sql = str(statement)
        params = parameters or statement.compile().params
        if "INSERT INTO public.lead_messages" in sql:
            self.inserted_message = params
            return Result()
        if "SELECT lead.phone" in sql:
            if params["lead_id"] == 101 and params["sales_person_id"] == 22:
                return Result(rows=[{"phone": "+15550000001"}])
            return Result()
        if "lead_messages" in sql:
            if params["lead_id"] != 101 or params["sales_person_id"] != 22:
                return Result()
            rows = self.message_rows
            if rows is None:
                rows = [{
                    "messages": "Hello CRM",
                    "message_datetime": datetime(2026, 9, 15, 10, 0),
                }]
            elif not rows:
                rows = [{"messages": None, "message_datetime": None}]
            return Result(rows=rows)
        if "lead_assignments" in sql and "leads" not in sql:
            return Result(rows=[(22,)])
        if "count(" in sql.lower():
            return Result(scalar=1)
        if "lead_assignments" in sql and "leads" in sql:
            return Result(rows=[LEAD])
        if "business_manager_assignments" in sql:
            if "SELECT business_manager_assignments.id" in sql:
                person_id = next(
                    (value for key, value in params.items()
                     if "sales_person_id" in key),
                    None,
                )
                return Result(
                    row=(1,)
                    if person_id == self.allowed_sales_person
                    else None
                )
            return Result(rows=[SALES])
        if "user_type_id" in sql:
            return Result(row=(20,))
        return Result(rows=[LEAD])


class StaffEngine:
    def __init__(self, allowed_sales_person=22, message_rows=None):
        self.connection = StaffConnection(allowed_sales_person, message_rows)

    def connect(self):
        return self.connection

    def begin(self):
        return self.connection


def setup_function():
    main.app.dependency_overrides.clear()


def teardown_function():
    main.app.dependency_overrides.clear()


def test_business_manager_me_returns_business_manager_role():
    main.app.dependency_overrides[staff.business_manager_user] = lambda: BM

    response = TestClient(main.app).get("/staff/business-manager/me")

    assert response.status_code == 200
    assert response.json()["user"]["user_type_id"] == 2


def test_sales_person_me_returns_sales_person_role():
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).get("/staff/sales-person/me")

    assert response.status_code == 200
    assert response.json()["user"]["user_type_id"] == 3


def test_business_manager_sees_only_assigned_sales_persons(monkeypatch):
    monkeypatch.setattr(staff, "engine", StaffEngine())
    main.app.dependency_overrides[staff.business_manager_user] = lambda: BM

    response = TestClient(main.app).get(
        "/staff/business-manager/sales-persons")

    assert response.status_code == 200
    assert [person["user_id"]
            for person in response.json()["sales_persons"]] == [22]


def test_business_manager_cannot_view_unassigned_sales_person_by_url(
    monkeypatch,
):
    monkeypatch.setattr(staff, "engine", StaffEngine(allowed_sales_person=22))
    main.app.dependency_overrides[staff.business_manager_user] = lambda: BM

    response = TestClient(main.app).get(
        "/staff/business-manager/sales-persons/99/leads")

    assert response.status_code == 404


def test_business_manager_can_view_assigned_sales_person_leads(monkeypatch):
    monkeypatch.setattr(staff, "engine", StaffEngine())
    main.app.dependency_overrides[staff.business_manager_user] = lambda: BM

    response = TestClient(main.app).get(
        "/staff/business-manager/sales-persons/22/leads")

    assert response.status_code == 200
    assert [lead["lead_id"] for lead in response.json()["leads"]] == [101]


def test_sales_person_sees_only_own_assigned_leads(monkeypatch):
    monkeypatch.setattr(staff, "engine", StaffEngine())
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).get("/staff/sales-person/leads")

    assert response.status_code == 200
    assert response.json()["leads"][0]["lead_id"] == 101


def test_sales_person_can_read_assigned_lead_messages(monkeypatch):
    monkeypatch.setattr(staff, "engine", StaffEngine())
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).get(
        "/staff/sales-person/leads/101/messages")

    assert response.status_code == 200
    assert response.json()["messages"] == [{
        "message": "Hello CRM",
        "message_datetime": "2026-09-15T10:00:00",
        "is_outgoing": False,
    }]


def test_sales_person_messages_identify_persisted_outgoing_reply(monkeypatch):
    marker = staff.OUTGOING_MESSAGE_MARKER
    monkeypatch.setattr(
        staff,
        "engine",
        StaffEngine(message_rows=[{
            "messages": f"{marker}Thanks",
            "message_datetime": datetime(2026, 9, 15, 10, 0),
        }]),
    )
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).get(
        "/staff/sales-person/leads/101/messages")

    assert response.status_code == 200
    assert response.json()["messages"] == [{
        "message": "Thanks",
        "message_datetime": "2026-09-15T10:00:00",
        "is_outgoing": True,
    }]


def test_sales_person_assigned_lead_can_have_no_messages(monkeypatch):
    monkeypatch.setattr(staff, "engine", StaffEngine(message_rows=[]))
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).get(
        "/staff/sales-person/leads/101/messages")

    assert response.status_code == 200
    assert response.json()["messages"] == []


def test_sales_person_cannot_read_unassigned_lead_messages(monkeypatch):
    monkeypatch.setattr(staff, "engine", StaffEngine())
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).get(
        "/staff/sales-person/leads/102/messages")

    assert response.status_code == 404


def test_sales_person_reply_sends_and_persists_outgoing_message(monkeypatch):
    engine = StaffEngine()
    monkeypatch.setattr(staff, "engine", engine)
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "phone-number-id")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "access-token")
    calls = []

    class MetaResponse:
        ok = True

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return MetaResponse()

    monkeypatch.setattr(staff.requests, "post", fake_post)
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).post(
        "/staff/sales-person/leads/101/messages",
        json={"message": "Thanks for reaching out"},
    )

    assert response.status_code == 200
    assert response.json()["message"] == "Thanks for reaching out"
    assert response.json()["is_outgoing"] is True
    assert calls[0][0].endswith("/phone-number-id/messages")
    assert calls[0][1]["headers"]["Authorization"] == "Bearer access-token"
    assert calls[0][1]["json"]["to"] == "15550000001"
    assert calls[0][1]["json"]["text"]["body"] == "Thanks for reaching out"
    assert engine.connection.inserted_message["message"].endswith(
        "Thanks for reaching out")
    assert engine.connection.inserted_message["lead_id"] == 101
    assert engine.connection.inserted_message["sales_person_id"] == 22
    assert engine.connection.inserted_message["message_datetime"] is not None


def test_sales_person_reply_requires_assigned_lead(monkeypatch):
    engine = StaffEngine()
    monkeypatch.setattr(staff, "engine", engine)
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "phone-number-id")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "access-token")
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).post(
        "/staff/sales-person/leads/102/messages",
        json={"message": "Hello"},
    )

    assert response.status_code == 404
    assert not hasattr(engine.connection, "inserted_message")


def test_roles_cannot_cross_access_staff_endpoints():
    main.app.dependency_overrides[auth.current_user] = lambda: BM
    client = TestClient(main.app)

    assert client.get("/staff/sales-person/leads").status_code == 403
    main.app.dependency_overrides[auth.current_user] = lambda: SALES
    assert client.get(
        "/staff/business-manager/sales-persons").status_code == 403


def test_staff_role_dependencies_reject_admin():
    main.app.dependency_overrides[auth.current_user] = lambda: {
        "user_id": 1, "user_type_id": 1, "status": 1,
    }
    client = TestClient(main.app)

    assert client.get("/staff/sales-person/leads").status_code == 403
    assert client.get(
        "/staff/business-manager/sales-persons").status_code == 403
