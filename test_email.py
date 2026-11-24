import pytest
from fastapi.testclient import TestClient

import backend.auth as auth
import backend.email as email_module
import backend.main as main
from backend.email_provider import EmailConfigurationError


class FakeResult:
    def __init__(self, rows=(), count=0):
        self.rows = list(rows)
        self.count = count

    def mappings(self):
        return self

    def all(self):
        return self.rows

    def scalar_one(self):
        return self.count


class FakeConnection:
    def __init__(self, rows=(), count=0):
        self.result = FakeResult(rows, count)
        self.statements = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement):
        self.statements.append(statement)
        return self.result


class FakeEngine:
    def __init__(self, rows=(), count=0):
        self.connection = FakeConnection(rows, count)

    def connect(self):
        return self.connection

    def begin(self):
        return self.connection


def _client_for_user(monkeypatch, user):
    monkeypatch.setitem(main.app.dependency_overrides, auth.current_user, lambda: user)
    return TestClient(main.app)


def test_salesperson_email_leads_query_is_assignment_scoped(monkeypatch):
    engine = FakeEngine([
        {"lead_id": 1, "name": "Assigned", "email": "assigned@example.com"},
        {"lead_id": 2, "name": "Malformed", "email": "not-an-email"},
    ])
    monkeypatch.setattr(email_module, "engine", engine)
    client = _client_for_user(
        monkeypatch,
        {"user_id": 23, "user_type_id": 3, "status": 1},
    )

    response = client.get("/email/leads")

    assert response.status_code == 200
    assert response.json()["leads"] == [
        {"lead_id": 1, "name": "Assigned", "email": "assigned@example.com"}
    ]
    statement = str(engine.connection.statements[0])
    assert "lead_assignments.unassigned_at IS NULL" in statement
    assert "lead_assignments.user_id" in statement
    assert 23 in engine.connection.statements[0].compile().params.values()


def test_salesperson_cannot_send_to_unassigned_lead(monkeypatch):
    engine = FakeEngine()
    monkeypatch.setattr(email_module, "engine", engine)
    monkeypatch.setattr(
        email_module,
        "send_email",
        lambda *_args: pytest.fail("Unauthorized recipient must not be sent"),
    )
    client = _client_for_user(
        monkeypatch,
        {"user_id": 23, "user_type_id": 3, "status": 1},
    )

    response = client.post(
        "/email/send",
        json={
            "recipients": [{"lead_id": 91, "email": "other@example.com"}],
            "subject": "Hello",
            "description": "Message",
        },
    )

    assert response.status_code == 403
    assert "not available" in response.json()["detail"]
    assert len(engine.connection.statements) == 1
    statement = str(engine.connection.statements[0])
    assert "lead_assignments.unassigned_at IS NULL" in statement
    assert "lead_assignments.user_id" in statement


def test_admin_email_leads_are_not_assignment_scoped(monkeypatch):
    engine = FakeEngine([
        {"lead_id": 1, "name": "Lead", "email": "lead@example.com"},
    ])
    monkeypatch.setattr(email_module, "engine", engine)
    client = _client_for_user(
        monkeypatch,
        {"user_id": 10, "user_type_id": 1, "status": 1},
    )

    response = client.get("/email/leads")

    assert response.status_code == 200
    assert response.json()["leads"][0]["email"] == "lead@example.com"
    assert "lead_assignments" not in str(engine.connection.statements[0])


def test_admin_send_deduplicates_and_records_unconfigured_failures(monkeypatch):
    engine = FakeEngine([
        {"lead_id": 1, "email": "person@example.com"},
        {"lead_id": 2, "email": "person@example.com"},
    ])
    monkeypatch.setattr(email_module, "engine", engine)
    monkeypatch.setattr(
        email_module,
        "smtp_settings",
        lambda: (_ for _ in ()).throw(
            EmailConfigurationError("Email delivery is not configured.")
        ),
    )
    client = _client_for_user(
        monkeypatch,
        {"user_id": 10, "user_type_id": 1, "status": 1},
    )

    response = client.post(
        "/email/send",
        json={
            "recipients": [
                {"lead_id": 1, "email": "PERSON@example.com"},
                {"lead_id": 2, "email": "person@example.com"},
            ],
            "subject": "Hello",
            "description": "Message",
        },
    )

    assert response.status_code == 200
    assert response.json()["sent_count"] == 0
    assert response.json()["failed_count"] == 1
    assert len(engine.connection.statements) == 2
    insert_values = engine.connection.statements[1].compile().params
    assert insert_values["recipient_email"] == "person@example.com"
    assert insert_values["status"] == "failed"


def test_salesperson_history_query_is_sender_scoped(monkeypatch):
    engine = FakeEngine(count=0)
    monkeypatch.setattr(email_module, "engine", engine)
    client = _client_for_user(
        monkeypatch,
        {"user_id": 23, "user_type_id": 3, "status": 1},
    )

    response = client.get("/email/history")

    assert response.status_code == 200
    history_query = engine.connection.statements[0]
    assert "email_history.sender_user_id" in str(history_query)
    assert 23 in history_query.compile().params.values()


def test_business_manager_cannot_access_email_module(monkeypatch):
    client = _client_for_user(
        monkeypatch,
        {"user_id": 31, "user_type_id": 2, "status": 1},
    )

    response = client.get("/email/leads")

    assert response.status_code == 403


def test_email_status_reports_missing_provider_without_secrets(monkeypatch):
    monkeypatch.setattr(
        email_module,
        "smtp_settings",
        lambda: (_ for _ in ()).throw(
            EmailConfigurationError("Email delivery is not configured.")
        ),
    )
    client = _client_for_user(
        monkeypatch,
        {"user_id": 10, "user_type_id": 1, "status": 1},
    )

    response = client.get("/email/status")

    assert response.status_code == 200
    assert response.json() == {
        "configured": False,
        "message": "Email delivery is not configured.",
    }
