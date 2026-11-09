from datetime import datetime
from uuid import uuid4

from fastapi.testclient import TestClient

import backend.main as main
import backend.staff as staff


SALES_PERSON = {
    "user_id": 22,
    "first_name": "Aisha",
    "last_name": "Agent",
    "email": "aisha@example.com",
    "phone": None,
    "user_type_id": 3,
    "status": 1,
}


class MessageResult:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return self._rows


class MessageConnection:
    def __init__(self, rows):
        self.rows = rows
        self.statement = None
        self.parameters = None

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement, parameters):
        self.statement = str(statement)
        self.parameters = parameters
        return MessageResult(self.rows)


class MessageEngine:
    def __init__(self, rows):
        self.connection = MessageConnection(rows)

    def connect(self):
        return self.connection


def setup_function():
    main.app.dependency_overrides.clear()


def teardown_function():
    main.app.dependency_overrides.clear()


def test_conversation_returns_both_directions_in_stable_order(monkeypatch):
    rows = [
        {
            "messages": "Hello from the lead",
            "message_datetime": datetime(2026, 11, 7, 10, 0),
        },
        {
            "messages": f"{staff.OUTGOING_MESSAGE_MARKER}Hello from Aisha",
            "message_datetime": datetime(2026, 11, 7, 10, 1),
        },
    ]
    engine = MessageEngine(rows)
    monkeypatch.setattr(staff, "engine", engine)
    main.app.dependency_overrides[staff.sales_person_user] = (
        lambda: SALES_PERSON
    )

    response = TestClient(main.app).get(
        "/staff/sales-person/leads/123/messages"
    )

    assert response.status_code == 200
    assert response.json()["messages"] == [
        {
            "message": "Hello from the lead",
            "message_datetime": "2026-11-07T10:00:00",
            "is_outgoing": False,
            "sender": "Lead",
        },
        {
            "message": "Hello from Aisha",
            "message_datetime": "2026-11-07T10:01:00",
            "is_outgoing": True,
            "sender": "You",
        },
    ]
    assert "assignment.user_id = :sales_person_id" in engine.connection.statement
    assert "assignment.unassigned_at IS NULL" in engine.connection.statement
    assert engine.connection.parameters == {
        "lead_id": 123,
        "sales_person_id": SALES_PERSON["user_id"],
    }


def test_salesperson_message_is_saved_only_after_provider_acceptance(
    monkeypatch,
):
    attempt_id = uuid4()
    accepted_messages = []
    provider_requests = []
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "test-phone-id")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "test-token")
    monkeypatch.setattr(
        staff,
        "_begin_manual_send_attempt",
        lambda **_kwargs: (attempt_id, "15550000001"),
    )

    class AcceptedResponse:
        ok = True

        @staticmethod
        def json():
            return {"messages": [{"id": "wamid.accepted-test"}]}

    def fake_post(url, **kwargs):
        provider_requests.append((url, kwargs))
        return AcceptedResponse()

    def record_outcome(_attempt_id, _lead_id, outcome, **kwargs):
        if outcome == "accepted":
            accepted_messages.append(kwargs["provider_message_id"])
        return True, False

    monkeypatch.setattr(staff.requests, "post", fake_post)
    monkeypatch.setattr(staff, "_record_manual_send_outcome", record_outcome)
    main.app.dependency_overrides[staff.sales_person_user] = (
        lambda: SALES_PERSON
    )

    response = TestClient(main.app).post(
        "/staff/sales-person/leads/123/messages",
        json={"message": "Hello from the salesperson"},
    )

    assert response.status_code == 200
    assert response.json()["message"] == "Hello from the salesperson"
    assert response.json()["is_outgoing"] is True
    assert len(provider_requests) == 1
    assert accepted_messages == ["wamid.accepted-test"]
