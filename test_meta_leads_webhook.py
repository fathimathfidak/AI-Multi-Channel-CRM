import hashlib
import hmac
import json
import logging

from fastapi.testclient import TestClient
import pytest

import backend.meta_leads_webhook as webhook
from backend.main import app


APP_SECRET = "sir-meta-leads-test-secret"
PAGE_TOKEN = "sir-meta-leads-page-token"
PAGE_ID = "sir-page-123"


@pytest.fixture(autouse=True)
def configure_meta_leads(monkeypatch):
    monkeypatch.setenv("META_LEADS_APP_SECRET", APP_SECRET)
    monkeypatch.setenv("META_LEADS_PAGE_ACCESS_TOKEN", PAGE_TOKEN)
    monkeypatch.setenv("META_LEADS_PAGE_ID", PAGE_ID)
    monkeypatch.setenv("META_LEADS_WEBHOOK_VERIFY_TOKEN", "sir-verify-token")
    monkeypatch.setenv("META_LEADS_GRAPH_API_VERSION", "v25.0")
    monkeypatch.setenv("META_APP_SECRET", "mam-app-secret-must-not-be-used")
    monkeypatch.setenv("META_PAGE_ACCESS_TOKEN", "mam-page-token-must-not-be-used")


def _lead_payload(leadgen_id="123456789", page_id=PAGE_ID):
    return {
        "object": "page",
        "entry": [
            {
                "id": page_id,
                "changes": [
                    {
                        "field": "leadgen",
                        "value": {
                            "leadgen_id": leadgen_id,
                            "page_id": page_id,
                            "form_id": "form-456",
                        },
                    }
                ],
            }
        ],
    }


def _signed_post(client, payload, secret=APP_SECRET):
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return client.post(
        "/meta-leads/webhook",
        content=body,
        headers={"X-Hub-Signature-256": f"sha256={digest}"},
    )


def test_verification_uses_only_meta_leads_token(monkeypatch):
    monkeypatch.setenv("META_WEBHOOK_VERIFY_TOKEN", "mam-verify-token")
    client = TestClient(app)

    response = client.get(
        "/meta-leads/webhook",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "sir-verify-token",
            "hub.challenge": "challenge-123",
        },
    )
    wrong = client.get(
        "/meta-leads/webhook",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "mam-verify-token",
            "hub.challenge": "challenge-123",
        },
    )

    assert response.status_code == 200
    assert response.text == "challenge-123"
    assert wrong.status_code == 403


def test_post_requires_signature_from_meta_leads_app(monkeypatch):
    client = TestClient(app)
    retrieval_calls = []
    monkeypatch.setattr(
        webhook,
        "_get_lead",
        lambda *args: retrieval_calls.append(args),
    )

    response = _signed_post(
        client,
        _lead_payload(),
        secret="mam-app-secret-must-not-be-used",
    )

    assert response.status_code == 401
    assert retrieval_calls == []


def test_post_fails_closed_when_new_app_credentials_are_missing(monkeypatch):
    monkeypatch.delenv("META_LEADS_PAGE_ACCESS_TOKEN")
    response = TestClient(app).post("/meta-leads/webhook", content=b"{}")

    assert response.status_code == 503
    assert "not configured" in response.json()["detail"]


def test_lead_event_retrieves_with_sir_token_and_persists(monkeypatch):
    client = TestClient(app)
    requests_seen = []
    saved = []

    class Response:
        ok = True

        @staticmethod
        def json():
            return {
                "id": "123456789",
                "created_time": "2026-11-13T08:00:00+0000",
                "form_id": "form-456",
                "page_id": PAGE_ID,
                "campaign_id": "campaign-789",
                "field_data": [
                    {"name": "full_name", "values": ["Test Lead"]},
                    {"name": "email", "values": ["lead@example.com"]},
                    {"name": "phone_number", "values": ["+15551234567"]},
                ],
            }

    def mock_get(url, params, timeout):
        requests_seen.append((url, params, timeout))
        return Response()

    monkeypatch.setattr(webhook.requests, "get", mock_get)
    monkeypatch.setattr(
        webhook,
        "_save_lead_to_crm",
        lambda values: saved.append(values) or True,
    )

    response = _signed_post(client, _lead_payload())

    assert response.status_code == 200
    assert response.json() == {
        "received": True,
        "processed": 1,
        "inserted": 1,
        "duplicates": 0,
        "ignored": 0,
    }
    assert requests_seen[0][0] == (
        "https://graph.facebook.com/v25.0/123456789"
    )
    assert requests_seen[0][1]["access_token"] == PAGE_TOKEN
    assert PAGE_TOKEN not in response.text
    assert saved[0]["leadgen_id"] == "123456789"
    assert saved[0]["page_id"] == PAGE_ID
    assert saved[0]["form_id"] == "form-456"
    assert saved[0]["name"] == "Test Lead"
    assert saved[0]["email"] == "lead@example.com"
    assert saved[0]["campaign_id"] == "campaign-789"


def test_page_allowlist_skips_unconfigured_page(monkeypatch):
    client = TestClient(app)
    retrieval_calls = []
    save_calls = []
    monkeypatch.setattr(
        webhook,
        "_get_lead",
        lambda *args: retrieval_calls.append(args),
    )
    monkeypatch.setattr(
        webhook,
        "_save_lead_to_crm",
        lambda *args: save_calls.append(args),
    )

    response = _signed_post(client, _lead_payload(page_id="other-page"))

    assert response.status_code == 200
    assert response.json()["ignored"] == 1
    assert retrieval_calls == []
    assert save_calls == []


def test_meta_failure_is_retryable_and_does_not_log_token(monkeypatch, caplog):
    client = TestClient(app)

    def fail_retrieval(*_args):
        raise webhook.MetaLeadAPIError("private response detail")

    monkeypatch.setattr(webhook, "_get_lead", fail_retrieval)
    caplog.set_level(logging.ERROR, logger=webhook.__name__)

    response = _signed_post(client, _lead_payload())

    assert response.status_code == 502
    assert PAGE_TOKEN not in response.text
    assert PAGE_TOKEN not in caplog.text
    assert "private response detail" not in caplog.text


def test_database_failure_is_retryable_without_exposing_error(
    monkeypatch,
    caplog,
):
    client = TestClient(app)
    monkeypatch.setattr(
        webhook,
        "_get_lead",
        lambda *_args: {"id": "123456789", "field_data": []},
    )

    def fail_persistence(_lead):
        raise RuntimeError("sensitive database detail")

    monkeypatch.setattr(webhook, "_save_lead_to_crm", fail_persistence)
    caplog.set_level(logging.ERROR, logger=webhook.__name__)

    response = _signed_post(client, _lead_payload())

    assert response.status_code == 502
    assert "sensitive database detail" not in response.text
    assert "sensitive database detail" not in caplog.text
    assert PAGE_TOKEN not in response.text
    assert PAGE_TOKEN not in caplog.text


class FakeCursor:
    def __init__(
        self,
        *,
        existing_phone_rows=None,
        source_row=(7,),
        inserted_row=(42,),
    ):
        self.existing_phone_rows = existing_phone_rows or []
        self.source_row = source_row
        self.inserted_row = inserted_row
        self.last_sql = ""
        self.executed_sql = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement, params=None):
        self.last_sql = str(statement)
        self.executed_sql.append((self.last_sql, params))

    def fetchall(self):
        return self.existing_phone_rows

    def fetchone(self):
        if "SELECT market_source_id" in self.last_sql:
            return self.source_row
        if "INSERT INTO public.leads" in self.last_sql:
            return self.inserted_row
        return None


class FakeConnection:
    def __init__(self, cursor):
        self.test_cursor = cursor
        self.committed = False
        self.rolled_back = False
        self.closed = False

    def cursor(self):
        return self.test_cursor

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        self.closed = True


def _db_lead(leadgen_id="123456789", phone=None):
    return {
        "leadgen_id": leadgen_id,
        "name": "Test Lead",
        "email": "lead@example.com",
        "phone": phone,
        "enquiry": "Interested",
        "campaign_id": "campaign-789",
        "location": None,
        "created_at": "2026-11-13T08:00:00+0000",
    }


def test_database_insert_uses_shared_engine_and_existing_assignment(
    monkeypatch,
):
    cursor = FakeCursor()
    connection = FakeConnection(cursor)
    monkeypatch.setattr(
        webhook,
        "engine",
        type("FakeEngine", (), {"raw_connection": lambda _self: connection})(),
    )
    assignments = []
    monkeypatch.setattr(
        webhook,
        "assign_lead_and_notify",
        lambda _cursor, lead_id: assignments.append(lead_id),
    )

    inserted = webhook._save_lead_to_crm(_db_lead(phone="+14155552671"))

    insert_sql, insert_values = next(
        item for item in cursor.executed_sql if "INSERT INTO public.leads" in item[0]
    )
    assert inserted is True
    assert connection.committed is True
    assert connection.closed is True
    assert insert_values["market_source_id"] == 7
    assert insert_values["meta_leadgen_id"] == "123456789"
    assert insert_values["canonical_phone"] == "+14155552671"
    assert "'Meta Ads'" in insert_sql
    assert assignments == [42]


def test_database_duplicate_meta_id_does_not_assign_again(monkeypatch):
    cursor = FakeCursor(inserted_row=None)
    connection = FakeConnection(cursor)
    monkeypatch.setattr(
        webhook,
        "engine",
        type("FakeEngine", (), {"raw_connection": lambda _self: connection})(),
    )
    assignments = []
    monkeypatch.setattr(
        webhook,
        "assign_lead_and_notify",
        lambda *_args: assignments.append(True),
    )

    inserted = webhook._save_lead_to_crm(_db_lead())

    assert inserted is False
    assert connection.rolled_back is True
    assert connection.closed is True
    assert assignments == []


def test_webhook_replay_creates_one_lead_and_assignment(monkeypatch):
    client = TestClient(app)
    persisted_lead_ids = set()
    insert_statements = []
    assignments = []

    class ReplayCursor(FakeCursor):
        def execute(self, statement, params=None):
            super().execute(statement, params)
            if "INSERT INTO public.leads" in self.last_sql:
                insert_statements.append(self.last_sql)
                leadgen_id = params["meta_leadgen_id"]
                if leadgen_id in persisted_lead_ids:
                    self.inserted_row = None
                else:
                    persisted_lead_ids.add(leadgen_id)
                    self.inserted_row = (42,)

    class LeadResponse:
        ok = True

        @staticmethod
        def json():
            return {
                "id": "123456789",
                "created_time": "2026-11-13T08:00:00+0000",
                "form_id": "form-456",
                "page_id": PAGE_ID,
                "field_data": [
                    {"name": "full_name", "values": ["Replay Lead"]},
                    {"name": "email", "values": ["replay@example.com"]},
                ],
            }

    monkeypatch.setattr(
        webhook.requests,
        "get",
        lambda *_args, **_kwargs: LeadResponse(),
    )
    monkeypatch.setattr(
        webhook,
        "engine",
        type(
            "FakeEngine",
            (),
            {
                "raw_connection": lambda _self: FakeConnection(
                    ReplayCursor()
                )
            },
        )(),
    )
    monkeypatch.setattr(
        webhook,
        "assign_lead_and_notify",
        lambda _cursor, lead_id: assignments.append(lead_id),
    )

    first = _signed_post(client, _lead_payload())
    replay = _signed_post(client, _lead_payload())

    assert first.status_code == 200
    assert first.json() == {
        "received": True,
        "processed": 1,
        "inserted": 1,
        "duplicates": 0,
        "ignored": 0,
    }
    assert replay.status_code == 200
    assert replay.json() == {
        "received": True,
        "processed": 1,
        "inserted": 0,
        "duplicates": 1,
        "ignored": 0,
    }
    assert persisted_lead_ids == {"123456789"}
    assert len(insert_statements) == 2
    assert all("ON CONFLICT DO NOTHING" in sql for sql in insert_statements)
    assert assignments == [42]


def test_database_duplicate_phone_is_skipped_before_insert(monkeypatch):
    cursor = FakeCursor(
        existing_phone_rows=[(12, "+14155552671", "+14155552671")]
    )
    connection = FakeConnection(cursor)
    monkeypatch.setattr(
        webhook,
        "engine",
        type("FakeEngine", (), {"raw_connection": lambda _self: connection})(),
    )
    assignments = []
    monkeypatch.setattr(
        webhook,
        "assign_lead_and_notify",
        lambda *_args: assignments.append(True),
    )

    inserted = webhook._save_lead_to_crm(_db_lead(phone="+14155552671"))

    assert inserted is False
    assert connection.rolled_back is True
    assert not any("INSERT INTO public.leads" in sql for sql, _ in cursor.executed_sql)
    assert assignments == []


def test_database_assignment_failure_rolls_back(monkeypatch):
    cursor = FakeCursor()
    connection = FakeConnection(cursor)
    monkeypatch.setattr(
        webhook,
        "engine",
        type("FakeEngine", (), {"raw_connection": lambda _self: connection})(),
    )

    def fail_assignment(*_args):
        raise RuntimeError("assignment failed")

    monkeypatch.setattr(webhook, "assign_lead_and_notify", fail_assignment)

    with pytest.raises(RuntimeError, match="assignment failed"):
        webhook._save_lead_to_crm(_db_lead())

    assert connection.rolled_back is True
    assert connection.committed is False
    assert connection.closed is True
