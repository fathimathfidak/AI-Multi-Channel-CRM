import hashlib
import hmac
import json
import logging
from datetime import datetime, timezone
from importlib import import_module
from fastapi.testclient import TestClient
import pytest

import backend.instagram_webhook as webhook
import backend.main as main


TEST_INSTAGRAM_APP_SECRET = "instagram-oauth-test-secret"
TEST_META_APP_SECRET = "parent-meta-webhook-test-secret"


@pytest.fixture(autouse=True)
def configure_webhook_secrets(monkeypatch):
    monkeypatch.setenv("META_APP_SECRET", TEST_META_APP_SECRET)
    monkeypatch.setenv("INSTAGRAM_APP_SECRET", TEST_INSTAGRAM_APP_SECRET)


class Result:
    def __init__(self, rows=None, row=None, rowcount=0, scalar=None):
        self.rows = rows or []
        self.row = row
        self.rowcount = rowcount
        self._scalar = scalar

    def mappings(self):
        return self

    def all(self):
        return self.rows

    def first(self):
        return self.row

    def scalar_one_or_none(self):
        return self._scalar


class WebhookConnection:
    def __init__(self):
        self.processed = {}
        self.statements = []
        self.posts = {
            "med-1": {
                "product_name": "Toyota Fortuner",
                "selling_price": "45000",
            }
        }
        self.accounts = {
            "acc-1": {
                "social_account_id": 1,
                "external_account_id": "acc-1",
                "username": "official_dealer",
                "access_token_encrypted": "test-token",
                "token_expires_at": datetime.now(timezone.utc),
                "granted_scopes": "instagram_business_manage_comments",
            }
        }

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement, parameters=None):
        sql = str(statement)
        self.statements.append(sql)
        values = parameters or {}

        if "INSERT INTO public.instagram_processed_comments" in sql:
            comment_id = values["comment_id"]
            if "'self'" in sql:
                status = "self"
            elif "'processing'" in sql:
                status = "processing"
            else:
                status = values.get("status", "processing")
            if "DO NOTHING" in sql and comment_id in self.processed:
                return Result(rowcount=0, scalar=None)
            self.processed[comment_id] = status
            return Result(rowcount=1, scalar=comment_id)

        if "UPDATE public.instagram_processed_comments" in sql:
            comment_id = values["comment_id"]
            if "'self'" in sql:
                status = "self"
            elif "'sent'" in sql:
                status = "sent"
            elif "'failed'" in sql:
                status = "failed"
            elif "'skipped'" in sql:
                status = "skipped"
            else:
                status = values.get("status", "processed")
            self.processed[comment_id] = status
            return Result(rowcount=1)

        if "SELECT p.product_name, p.selling_price" in sql:
            media_id = values["media_id"]
            product = self.posts.get(media_id)
            return Result(row=product)

        if "SELECT social_account_id, external_account_id" in sql:
            account_id = values["external_account_id"]
            account = self.accounts.get(account_id)
            return Result(row=account)

        raise AssertionError(f"Unexpected SQL: {sql}")


class WebhookEngine:
    def __init__(self):
        self.connection = WebhookConnection()

    def connect(self):
        return self.connection

    def begin(self):
        return self.connection


def _webhook_payload(comment_id, text, from_id, from_username, media_id="med-1", account_id="acc-1"):
    return {
        "object": "instagram",
        "entry": [
            {
                "id": account_id,
                "changes": [
                    {
                        "field": "comments",
                        "value": {
                            "id": comment_id,
                            "text": text,
                            "media": {"id": media_id},
                            "from": {"id": from_id, "username": from_username},
                        },
                    }
                ],
            }
        ]
    }


def _mock_response(payload, ok=True, status_code=200):
    class MockResponse:
        def __init__(self):
            self.ok = ok
            self.status_code = status_code

        def json(self):
            return payload

    return MockResponse()


def _signed_post(client, payload):
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    digest = hmac.new(
        TEST_META_APP_SECRET.encode("utf-8"),
        body,
        hashlib.sha256,
    ).hexdigest()
    return client.post(
        "/instagram/webhook",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": f"sha256={digest}",
        },
    )


def setup_function():
    main.app.dependency_overrides.clear()


def teardown_function():
    main.app.dependency_overrides.clear()


def test_customer_comment_generates_and_sends_single_reply(monkeypatch):
    engine = WebhookEngine()
    requests_sent = []

    monkeypatch.setattr(webhook, "engine", engine)
    monkeypatch.setattr(webhook, "_valid_token", lambda _account: "safe-token")
    monkeypatch.setattr(webhook, "meta_graph_api_version", lambda: "v25.0")
    monkeypatch.setattr(
        webhook,
        "generate_product_reply",
        lambda product, price, message: f"The price of {product} is {price}",
    )

    def mock_post(url, data=None, timeout=None):
        requests_sent.append({"url": url, "data": data})
        return _mock_response({"id": "rep-101"})

    monkeypatch.setattr(webhook.requests, "post", mock_post)

    client = TestClient(main.app)
    payload = _webhook_payload(
        comment_id="comm-1",
        text="How much is this vehicle?",
        from_id="user-123",
        from_username="prospective_buyer",
    )

    result = _signed_post(client, payload)

    assert result.status_code == 200
    assert result.json() == {"received": True, "comment_events": 1}
    assert len(requests_sent) == 1
    assert "comm-1/replies" in requests_sent[0]["url"]
    assert requests_sent[0]["data"]["message"] == "The price of Toyota Fortuner is 45000"
    assert engine.connection.processed["comm-1"] == "replied"
    assert engine.connection.processed["rep-101"] == "self"


def test_duplicate_customer_comment_is_skipped(monkeypatch, caplog):
    engine = WebhookEngine()
    requests_sent = []

    monkeypatch.setattr(webhook, "engine", engine)
    monkeypatch.setattr(webhook, "_valid_token", lambda _account: "safe-token")
    monkeypatch.setattr(webhook, "meta_graph_api_version", lambda: "v25.0")
    monkeypatch.setattr(
        webhook,
        "generate_product_reply",
        lambda product, price, message: "Reply",
    )

    def mock_post(url, data=None, timeout=None):
        requests_sent.append({"url": url, "data": data})
        return _mock_response({"id": "rep-102"})

    monkeypatch.setattr(webhook.requests, "post", mock_post)

    client = TestClient(main.app)
    payload = _webhook_payload(
        comment_id="comm-2",
        text="Price please",
        from_id="user-123",
        from_username="prospective_buyer",
    )

    with caplog.at_level(logging.WARNING, logger=webhook.__name__):
        first_result = _signed_post(client, payload)
        second_result = _signed_post(client, payload)

    assert first_result.status_code == 200
    assert second_result.status_code == 200
    assert len(requests_sent) == 1
    assert "claim_result=duplicate" in caplog.text
    assert "worker_scheduled=false" in caplog.text
    assert "comm-2" not in caplog.text


def test_webhook_diagnostics_cover_safe_processing_stages(
    monkeypatch,
    caplog,
):
    engine = WebhookEngine()
    monkeypatch.setattr(webhook, "engine", engine)
    monkeypatch.setattr(webhook, "_valid_token", lambda _account: "private-token")
    monkeypatch.setattr(webhook, "meta_graph_api_version", lambda: "v25.0")
    monkeypatch.setattr(
        webhook,
        "generate_product_reply",
        lambda *_args: "private-reply-text",
    )
    monkeypatch.setattr(
        webhook.requests,
        "post",
        lambda *_args, **_kwargs: _mock_response(
            {"id": "private-reply-id"},
            status_code=200,
        ),
    )

    client = TestClient(main.app)
    payload = _webhook_payload(
        comment_id="private-comment-id",
        text="private comment text",
        from_id="private-customer-id",
        from_username="private-customer-name",
        media_id="med-1",
    )

    with caplog.at_level(logging.WARNING, logger=webhook.__name__):
        response = _signed_post(client, payload)

    diagnostic_lines = [
        record.getMessage()
        for record in caplog.records
        if record.name == webhook.__name__
        and "Instagram webhook diagnostic" in record.getMessage()
    ]
    request_ids = {
        line.split("request_id=", 1)[1].split()[0]
        for line in diagnostic_lines
    }

    assert response.status_code == 200
    assert len(request_ids) == 1
    assert len(next(iter(request_ids))) == 32
    assert all("event_index=" in line for line in diagnostic_lines)
    assert "object_type=instagram entries=1 changes=1 fields=comments" in caplog.text
    assert "entry_id_state=nonzero" in caplog.text
    assert "claim_result=claimed" in caplog.text
    assert "account_match=true" in caplog.text
    assert "worker_scheduled=true" in caplog.text
    assert "self_comment_check=false" in caplog.text
    assert "product_match=true" in caplog.text
    assert "ai_result=success" in caplog.text
    assert "http_status=200" in caplog.text
    assert "result=success" in caplog.text
    for private_value in (
        "acc-1",
        "private-comment-id",
        "private-customer-id",
        "private-customer-name",
        "med-1",
        "private comment text",
        "private-token",
        "private-reply-text",
        "private-reply-id",
        TEST_META_APP_SECRET,
        TEST_INSTAGRAM_APP_SECRET,
    ):
        assert private_value not in caplog.text


@pytest.mark.parametrize(
    ("account_id", "entry_id_state"),
    [
        ("absent", "missing"),
        (None, "missing"),
        (0, "zero"),
        ("0", "zero"),
    ],
)
def test_missing_or_zero_entry_id_is_not_claimed(
    monkeypatch,
    caplog,
    account_id,
    entry_id_state,
):
    engine = WebhookEngine()
    monkeypatch.setattr(webhook, "engine", engine)

    client = TestClient(main.app)
    payload = _webhook_payload(
        comment_id="private-zero-id-comment",
        text="private comment text",
        from_id="acc-1",
        from_username="private-customer-name",
        account_id=account_id,
    )
    if account_id == "absent":
        del payload["entry"][0]["id"]

    with caplog.at_level(logging.WARNING, logger=webhook.__name__):
        response = _signed_post(client, payload)

    assert response.status_code == 200
    assert engine.connection.processed == {}
    assert f"entry_id_state={entry_id_state}" in caplog.text
    assert "claim_result=invalid_account_id" in caplog.text
    assert "worker_scheduled=false" in caplog.text
    assert "private-zero-id-comment" not in caplog.text
    assert "private-customer-name" not in caplog.text
    assert "private comment text" not in caplog.text


def test_unmatched_entry_id_is_not_claimed(monkeypatch, caplog):
    engine = WebhookEngine()
    monkeypatch.setattr(webhook, "engine", engine)

    client = TestClient(main.app)
    payload = _webhook_payload(
        comment_id="private-unmatched-comment",
        text="private comment text",
        from_id="acc-1",
        from_username="private-customer-name",
        account_id="unmatched-account",
    )

    with caplog.at_level(logging.WARNING, logger=webhook.__name__):
        response = _signed_post(client, payload)

    assert response.status_code == 200
    assert engine.connection.processed == {}
    assert "entry_id_state=nonzero" in caplog.text
    assert "account_match=false" in caplog.text
    assert "claim_result=account_not_matched" in caplog.text
    assert "worker_scheduled=false" in caplog.text
    assert "private-unmatched-comment" not in caplog.text


def test_invalid_then_valid_delivery_with_same_comment_id_is_claimed(
    monkeypatch,
    caplog,
):
    engine = WebhookEngine()
    scheduled = []
    monkeypatch.setattr(webhook, "engine", engine)

    async def record_scheduled_worker(event, comment_id, *_args):
        scheduled.append((event["instagram_account_id"], comment_id))

    monkeypatch.setattr(
        webhook,
        "_process_claimed_comment",
        record_scheduled_worker,
    )

    client = TestClient(main.app)
    invalid_payload = _webhook_payload(
        comment_id="retry-after-invalid-entry",
        text="private comment text",
        from_id="acc-1",
        from_username="private-customer-name",
        account_id="0",
    )
    valid_payload = _webhook_payload(
        comment_id="retry-after-invalid-entry",
        text="private comment text",
        from_id="customer-1",
        from_username="private-customer-name",
        account_id="acc-1",
    )

    with caplog.at_level(logging.WARNING, logger=webhook.__name__):
        invalid_response = _signed_post(client, invalid_payload)
        valid_response = _signed_post(client, valid_payload)

    assert invalid_response.status_code == 200
    assert valid_response.status_code == 200
    assert engine.connection.processed == {
        "retry-after-invalid-entry": "processing",
    }
    assert scheduled == [("acc-1", "retry-after-invalid-entry")]
    assert "claim_result=invalid_account_id" in caplog.text
    assert "claim_result=claimed" in caplog.text
    active_account_index = next(
        index
        for index, statement in enumerate(engine.connection.statements)
        if "FROM public.social_accounts" in statement
        and "FOR SHARE" in statement
    )
    claim_index = next(
        index
        for index, statement in enumerate(engine.connection.statements)
        if "INSERT INTO public.instagram_processed_comments" in statement
    )
    assert active_account_index < claim_index


def test_self_authored_comment_by_id_is_skipped(monkeypatch, caplog):
    engine = WebhookEngine()
    requests_sent = []
    ai_calls = []

    monkeypatch.setattr(webhook, "engine", engine)
    monkeypatch.setattr(
        webhook,
        "generate_product_reply",
        lambda *args: ai_calls.append(args) or "Reply",
    )
    monkeypatch.setattr(
        webhook.requests,
        "post",
        lambda *args, **kwargs: requests_sent.append(True) or _mock_response({"id": "rep-999"}),
    )

    client = TestClient(main.app)
    payload = _webhook_payload(
        comment_id="self-comm-1",
        text="Automated reply text",
        from_id="acc-1",
        from_username="official_dealer",
    )

    result = _signed_post(client, payload)

    assert result.status_code == 200
    assert result.json() == {"received": True, "comment_events": 1}
    assert "Automated reply text" not in caplog.text
    assert len(requests_sent) == 0
    assert len(ai_calls) == 0
    assert engine.connection.processed["self-comm-1"] == "self"


def test_self_authored_comment_by_username_is_skipped(monkeypatch):
    engine = WebhookEngine()
    requests_sent = []
    ai_calls = []

    monkeypatch.setattr(webhook, "engine", engine)
    monkeypatch.setattr(
        webhook,
        "generate_product_reply",
        lambda *args: ai_calls.append(args) or "Reply",
    )
    monkeypatch.setattr(
        webhook.requests,
        "post",
        lambda *args, **kwargs: requests_sent.append(True) or _mock_response({"id": "rep-999"}),
    )

    client = TestClient(main.app)
    payload = _webhook_payload(
        comment_id="self-comm-2",
        text="Automated reply text",
        from_id="different-scoped-id",
        from_username="official_dealer",
    )

    result = _signed_post(client, payload)

    assert result.status_code == 200
    assert len(requests_sent) == 0
    assert len(ai_calls) == 0
    assert engine.connection.processed["self-comm-2"] == "skipped"


def test_webhook_verification(monkeypatch):
    monkeypatch.setenv("META_WEBHOOK_VERIFY_TOKEN", "verify-secret-123")
    client = TestClient(main.app)

    valid = client.get(
        "/instagram/webhook",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "verify-secret-123",
            "hub.challenge": "11223344",
        },
    )

    invalid = client.get(
        "/instagram/webhook",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "wrong-secret",
            "hub.challenge": "11223344",
        },
    )

    assert valid.status_code == 200
    assert valid.text == "11223344"
    assert invalid.status_code == 403


def test_webhook_signature_rejects_missing_header_and_logs_reason(
    caplog,
):
    client = TestClient(main.app)
    body = json.dumps(_webhook_payload(
        "missing-signature",
        "Comment",
        "buyer-1",
        "buyer",
    )).encode("utf-8")

    with caplog.at_level(logging.WARNING, logger=webhook.__name__):
        response = client.post(
            "/instagram/webhook",
            content=body,
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 401
    assert "reason=missing" in caplog.text
    assert TEST_META_APP_SECRET not in caplog.text
    assert TEST_INSTAGRAM_APP_SECRET not in caplog.text


def test_webhook_signature_rejects_invalid_header_and_logs_reason(caplog):
    client = TestClient(main.app)
    body = json.dumps(_webhook_payload(
        "invalid-signature",
        "Comment",
        "buyer-1",
        "buyer",
    )).encode("utf-8")

    with caplog.at_level(logging.WARNING, logger=webhook.__name__):
        response = client.post(
            "/instagram/webhook",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": "sha256=" + "0" * 64,
            },
        )

    assert response.status_code == 401
    assert "reason=mismatch" in caplog.text
    assert TEST_META_APP_SECRET not in caplog.text
    assert TEST_INSTAGRAM_APP_SECRET not in caplog.text


def test_comment_events_accept_only_instagram_comments():
    payload = _webhook_payload(
        "comment-1",
        "Comment",
        "buyer-1",
        "buyer",
    )
    payload["entry"][0]["changes"].append({
        "field": "messages",
        "value": {"text": "not a comment"},
    })

    events = webhook._comment_events(payload)
    non_instagram_payload = {**payload, "object": "page"}

    assert len(events) == 1
    assert events[0]["comment_id"] == "comment-1"
    assert webhook._comment_events(non_instagram_payload) == []


def test_webhook_diagnostic_shape_sanitizes_unrecognized_labels():
    summary = webhook._webhook_diagnostic_shape({
        "object": "unrecognized-object-value",
        "entry": [
            {
                "changes": [
                    {"field": "unrecognized-field-value"},
                ],
            }
        ],
    })

    assert summary == ("other", 1, 1, "other")


def test_ai_failure_records_failed_status(monkeypatch):
    engine = WebhookEngine()
    requests_sent = []

    monkeypatch.setattr(webhook, "engine", engine)
    monkeypatch.setattr(webhook, "_valid_token", lambda _account: "safe-token")
    monkeypatch.setattr(webhook, "meta_graph_api_version", lambda: "v25.0")

    def raise_ai_error(*_args):
        raise RuntimeError("Ollama connection timed out")

    monkeypatch.setattr(webhook, "generate_product_reply", raise_ai_error)
    monkeypatch.setattr(
        webhook.requests,
        "post",
        lambda *args, **kwargs: requests_sent.append(True) or _mock_response({"id": "rep-999"}),
    )

    client = TestClient(main.app)
    payload = _webhook_payload(
        comment_id="fail-comm-1",
        text="What is the price?",
        from_id="buyer-1",
        from_username="buyer_one",
    )

    result = _signed_post(client, payload)

    assert result.status_code == 200
    assert result.json() == {"received": True, "comment_events": 1}
    assert len(requests_sent) == 0
    assert engine.connection.processed["fail-comm-1"] == "failed"


def test_meta_reply_failure_records_failed_status(monkeypatch):
    engine = WebhookEngine()

    monkeypatch.setattr(webhook, "engine", engine)
    monkeypatch.setattr(webhook, "_valid_token", lambda _account: "safe-token")
    monkeypatch.setattr(webhook, "meta_graph_api_version", lambda: "v25.0")
    monkeypatch.setattr(
        webhook,
        "generate_product_reply",
        lambda *args: "Vehicle price is 45000",
    )

    def raise_meta_error(*_args, **_kwargs):
        raise webhook.requests.RequestException("Meta API timeout")

    monkeypatch.setattr(webhook.requests, "post", raise_meta_error)

    client = TestClient(main.app)
    payload = _webhook_payload(
        comment_id="fail-comm-2",
        text="What is the price?",
        from_id="buyer-2",
        from_username="buyer_two",
    )

    result = _signed_post(client, payload)

    assert result.status_code == 200
    assert result.json() == {"received": True, "comment_events": 1}
    assert engine.connection.processed["fail-comm-2"] == "unknown"


def test_migration_create_instagram_processed_comments(monkeypatch):
    migration = import_module(
        "backend.alembic.versions.20261023_15_create_instagram_processed_comments"
    )
    calls = []

    class Operations:
        def __getattr__(self, name):
            def record(*args, **kwargs):
                calls.append((name, args, kwargs))
            return record

    monkeypatch.setattr(migration, "op", Operations())

    migration.upgrade()
    execute_call = next(call for call in calls if call[0] == "execute")
    sql = " ".join(str(execute_call[1][0]).lower().split())
    assert "create table if not exists public.instagram_processed_comments" in sql
    assert "comment_id varchar(255) primary key" in sql
    assert "status varchar(50) not null default 'processing'" in sql
    assert "created_at timestamptz not null default current_timestamp" in sql
    assert "updated_at timestamptz not null default current_timestamp" in sql
    assert "constraint ck_instagram_processed_comments_status" in sql
    assert "check (status in (" in sql
    assert (
        "'processing', 'replied', 'failed', 'skipped', 'unknown'"
    ) in sql

    migration.downgrade()
    drop_table = next(call for call in calls if call[0] == "drop_table")
    assert drop_table[1][0] == "instagram_processed_comments"
    assert drop_table[2]["schema"] == "public"
