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
    allowed_comment_statuses = {
        "processing",
        "replied",
        "failed",
        "skipped",
        "unknown",
    }

    def __init__(self):
        self.processed = {}
        self.statements = []
        self.posts = {
            "med-1": {
                "product_name": "Toyota Fortuner",
                "product_description": "Four-door SUV",
                "selling_price": "45000",
                "discount_percentage": "10",
                "tax_percentage": "5",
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
            status = next(
                (
                    candidate
                    for candidate in self.allowed_comment_statuses
                    if f"'{candidate}'" in sql
                ),
                values.get("status", "processing"),
            )
            if status not in self.allowed_comment_statuses:
                raise AssertionError(
                    f"Status violates the Instagram database constraint: {status}"
                )
            if "DO NOTHING" in sql and comment_id in self.processed:
                return Result(rowcount=0, scalar=None)
            self.processed[comment_id] = status
            return Result(rowcount=1, scalar=comment_id)

        if "UPDATE public.instagram_processed_comments" in sql:
            comment_id = values["comment_id"]
            status = values.get("status")
            if status is None:
                status = next(
                    (
                        candidate
                        for candidate in self.allowed_comment_statuses
                        if f"'{candidate}'" in sql
                    ),
                    None,
                )
            if status not in self.allowed_comment_statuses:
                raise AssertionError(
                    f"Status violates the Instagram database constraint: {status}"
                )
            self.processed[comment_id] = status
            return Result(rowcount=1)

        if "FROM public.social_media_posts AS s" in sql:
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


def _webhook_payload(
    comment_id,
    text,
    from_id,
    from_username,
    media_id="med-1",
    account_id="acc-1",
    parent_id=None,
    timestamp=None,
):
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
                            "parent_id": parent_id,
                            "timestamp": timestamp,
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
        TEST_INSTAGRAM_APP_SECRET.encode("utf-8"),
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
        lambda product, price, message, **_kwargs: (
            f"The price of {product} is {price}"
        ),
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
    assert requests_sent[0]["data"]["message"] == (
        "@prospective_buyer The price of Toyota Fortuner is 45000"
    )
    assert engine.connection.processed["comm-1"] == "replied"
    assert engine.connection.processed["rep-101"] == "skipped"


def test_discount_question_uses_verified_database_percentage(monkeypatch):
    engine = WebhookEngine()
    requests_sent = []

    monkeypatch.setattr(webhook, "engine", engine)
    monkeypatch.setattr(webhook, "_valid_token", lambda _account: "safe-token")
    monkeypatch.setattr(webhook, "meta_graph_api_version", lambda: "v25.0")
    monkeypatch.setattr(
        webhook.requests,
        "post",
        lambda url, data=None, timeout=None: (
            requests_sent.append({"url": url, "data": data})
            or _mock_response({"id": "rep-discount"})
        ),
    )

    client = TestClient(main.app)
    payload = _webhook_payload(
        comment_id="discount-comment",
        text="What percentage discount are you offering?",
        from_id="buyer-123",
        from_username="prospective_buyer",
    )

    response = _signed_post(client, payload)

    product_query = next(
        statement
        for statement in engine.connection.statements
        if "FROM public.social_media_posts AS s" in statement
    )
    assert response.status_code == 200
    assert "p.discount_percentage" in product_query
    assert len(requests_sent) == 1
    assert requests_sent[0]["data"]["message"] == (
        "@prospective_buyer The listed discount for Toyota Fortuner is 10%."
    )


def test_duplicate_customer_comment_is_skipped(monkeypatch, caplog):
    engine = WebhookEngine()
    requests_sent = []

    monkeypatch.setattr(webhook, "engine", engine)
    monkeypatch.setattr(webhook, "_valid_token", lambda _account: "safe-token")
    monkeypatch.setattr(webhook, "meta_graph_api_version", lambda: "v25.0")
    monkeypatch.setattr(
        webhook,
        "generate_product_reply",
        lambda product, price, message, **_kwargs: "Reply",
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
        lambda *_args, **_kwargs: "private-reply-text",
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
    assert "reply_result=success" in caplog.text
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
        lambda *args, **_kwargs: ai_calls.append(args) or "Reply",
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
    assert engine.connection.processed["self-comm-1"] == "skipped"


def test_self_authored_comment_by_username_is_skipped(monkeypatch):
    engine = WebhookEngine()
    requests_sent = []
    ai_calls = []

    monkeypatch.setattr(webhook, "engine", engine)
    monkeypatch.setattr(
        webhook,
        "generate_product_reply",
        lambda *args, **_kwargs: ai_calls.append(args) or "Reply",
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


def test_webhook_signature_rejects_parent_app_signature_and_logs_reason(caplog):
    client = TestClient(main.app)
    body = json.dumps(_webhook_payload(
        "invalid-signature",
        "Comment",
        "buyer-1",
        "buyer",
    )).encode("utf-8")
    parent_app_signature = hmac.new(
        TEST_META_APP_SECRET.encode("utf-8"),
        body,
        hashlib.sha256,
    ).hexdigest()

    with caplog.at_level(logging.WARNING, logger=webhook.__name__):
        response = client.post(
            "/instagram/webhook",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": f"sha256={parent_app_signature}",
            },
        )

    assert response.status_code == 401
    assert "reason=mismatch" in caplog.text
    assert TEST_META_APP_SECRET not in caplog.text
    assert TEST_INSTAGRAM_APP_SECRET not in caplog.text


def test_comment_events_accept_only_comments_webhook_field():
    payload = _webhook_payload(
        "comment-1",
        "Comment",
        "buyer-1",
        "buyer",
    )
    payload["entry"][0]["changes"].append({
        "field": "mentions",
        "value": {
            "comment_id": "17890000000001",
            "media_id": "med-mention",
        },
    })
    payload["entry"][0]["changes"].append({
        "field": "messages",
        "value": {"text": "not a comment"},
    })

    events = webhook._comment_events(payload)
    non_instagram_payload = {**payload, "object": "page"}

    assert len(events) == 1
    assert events[0]["comment_id"] == "comment-1"
    assert webhook._comment_events(non_instagram_payload) == []


def test_business_mention_comment_uses_mentions_edge_and_dedupes(
    monkeypatch,
    caplog,
):
    engine = WebhookEngine()
    gets = []
    posts = []
    monkeypatch.setattr(webhook, "engine", engine)
    monkeypatch.setattr(webhook, "_valid_token", lambda _account: "safe-token")
    monkeypatch.setattr(webhook, "meta_graph_api_version", lambda: "v25.0")

    def unexpected_get(url, params=None, timeout=None):
        gets.append({"url": url, "params": params})
        raise AssertionError("Comment notification already includes details")

    def mock_post(url, data=None, timeout=None):
        posts.append({"url": url, "data": data})
        return _mock_response({"id": "17890000000002"})

    monkeypatch.setattr(webhook.requests, "get", unexpected_get)
    monkeypatch.setattr(webhook.requests, "post", mock_post)
    client = TestClient(main.app)
    payload = _webhook_payload(
        comment_id="17890000000001",
        text="@official_dealer What percentage discount are you offering?",
        from_id="buyer-1",
        from_username="prospective_buyer",
    )

    with caplog.at_level(logging.WARNING, logger=webhook.__name__):
        first = _signed_post(client, payload)
        duplicate = _signed_post(client, payload)

    assert first.status_code == duplicate.status_code == 200
    assert first.json() == {"received": True, "comment_events": 1}
    assert gets == []
    assert len(posts) == 1
    assert posts[0]["url"] == (
        "https://graph.instagram.com/v25.0/acc-1/mentions"
    )
    assert posts[0]["data"]["comment_id"] == "17890000000001"
    assert posts[0]["data"]["media_id"] == "med-1"
    assert posts[0]["data"]["message"] == (
        "@prospective_buyer The listed discount for Toyota Fortuner is 10%."
    )
    assert "@official_dealer" not in posts[0]["data"]["message"]
    assert engine.connection.processed["17890000000001"] == "replied"
    assert "claim_result=duplicate" in caplog.text


def test_follow_up_reply_uses_parent_context_and_top_level_target(
    monkeypatch,
):
    engine = WebhookEngine()
    gets = []
    posts = []
    monkeypatch.setattr(webhook, "engine", engine)
    monkeypatch.setattr(webhook, "_valid_token", lambda _account: "safe-token")
    monkeypatch.setattr(webhook, "meta_graph_api_version", lambda: "v25.0")

    def mock_get(url, params=None, timeout=None):
        gets.append({"url": url, "params": params})
        if url.endswith("/17890000000010/replies"):
            return _mock_response({
                "data": [
                    {
                        "id": "17890000000011",
                        "text": "What percentage discount are you offering?",
                        "from": {
                            "id": "buyer-1",
                            "username": "prospective_buyer",
                        },
                        "timestamp": "2026-01-01T00:00:01+00:00",
                    },
                    {
                        "id": "17890000000012",
                        "text": "The listed discount is 10%.",
                        "from": {
                            "id": "acc-1",
                            "username": "official_dealer",
                        },
                        "timestamp": "2026-01-01T00:00:02+00:00",
                    },
                    {
                        "id": "17890000000013",
                        "text": "And what about that?",
                        "from": {
                            "id": "buyer-1",
                            "username": "prospective_buyer",
                        },
                        "timestamp": "2026-01-01T00:00:03+00:00",
                    },
                    {
                        "id": "17890000000015",
                        "text": "What is the price?",
                        "from": {
                            "id": "buyer-1",
                            "username": "prospective_buyer",
                        },
                        "timestamp": "2026-01-01T00:00:04+00:00",
                    },
                ]
            })
        return _mock_response({
            "id": "17890000000010",
            "text": "Listing discussion",
            "from": {
                "id": "acc-1",
                "username": "official_dealer",
            },
            "parent_id": None,
            "timestamp": "2026-01-01T00:00:00+00:00",
        })

    def mock_post(url, data=None, timeout=None):
        posts.append({"url": url, "data": data})
        return _mock_response({"id": "17890000000014"})

    monkeypatch.setattr(webhook.requests, "get", mock_get)
    monkeypatch.setattr(webhook.requests, "post", mock_post)
    client = TestClient(main.app)
    payload = _webhook_payload(
        comment_id="17890000000013",
        text="And what about that?",
        from_id="buyer-1",
        from_username=None,
        parent_id="17890000000010",
        timestamp="2026-01-01T00:00:03+00:00",
    )

    response = _signed_post(client, payload)

    assert response.status_code == 200
    assert len(gets) == 2
    assert gets[0]["url"].endswith("/17890000000010")
    assert gets[1]["url"].endswith("/17890000000010/replies")
    assert len(posts) == 1
    assert posts[0]["url"].endswith("/17890000000010/replies")
    assert posts[0]["data"]["message"] == (
        "@prospective_buyer The listed discount for Toyota Fortuner is 10%."
    )


def test_follow_up_is_not_sent_without_resolvable_top_level_comment(
    monkeypatch,
):
    engine = WebhookEngine()
    posts = []
    monkeypatch.setattr(webhook, "engine", engine)
    monkeypatch.setattr(webhook, "_valid_token", lambda _account: "safe-token")
    monkeypatch.setattr(webhook, "meta_graph_api_version", lambda: "v25.0")

    def fail_parent_lookup(*_args, **_kwargs):
        raise webhook.requests.RequestException("synthetic Meta read failure")

    monkeypatch.setattr(webhook.requests, "get", fail_parent_lookup)
    monkeypatch.setattr(
        webhook.requests,
        "post",
        lambda *args, **kwargs: posts.append(args[0]),
    )
    client = TestClient(main.app)
    payload = _webhook_payload(
        comment_id="17890000000031",
        text="And what about that?",
        from_id="buyer-1",
        from_username="prospective_buyer",
        parent_id="17890000000030",
        timestamp="2026-01-01T00:00:03+00:00",
    )

    response = _signed_post(client, payload)

    assert response.status_code == 200
    assert posts == []
    assert engine.connection.processed["17890000000031"] == "failed"


def test_missing_customer_username_does_not_use_business_username(
    monkeypatch,
):
    engine = WebhookEngine()
    posts = []
    monkeypatch.setattr(webhook, "engine", engine)
    monkeypatch.setattr(webhook, "_valid_token", lambda _account: "safe-token")
    monkeypatch.setattr(webhook, "meta_graph_api_version", lambda: "v25.0")
    monkeypatch.setattr(
        webhook.requests,
        "post",
        lambda url, data=None, timeout=None: (
            posts.append({"url": url, "data": data})
            or _mock_response({"id": "reply-without-username"})
        ),
    )
    client = TestClient(main.app)
    payload = _webhook_payload(
        comment_id="comment-without-username",
        text="What percentage discount?",
        from_id="buyer-1",
        from_username=None,
    )

    response = _signed_post(client, payload)

    assert response.status_code == 200
    assert len(posts) == 1
    assert posts[0]["data"]["message"] == (
        "The listed discount for Toyota Fortuner is 10%."
    )
    assert "@official_dealer" not in posts[0]["data"]["message"]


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

    def raise_ai_error(*_args, **_kwargs):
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
        lambda *args, **_kwargs: "Vehicle price is 45000",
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


def test_unconfirmed_reply_response_stays_unknown_and_is_not_retried(
    monkeypatch,
):
    engine = WebhookEngine()
    requests_sent = []
    monkeypatch.setattr(webhook, "engine", engine)
    monkeypatch.setattr(webhook, "_valid_token", lambda _account: "safe-token")
    monkeypatch.setattr(webhook, "meta_graph_api_version", lambda: "v25.0")
    monkeypatch.setattr(
        webhook,
        "generate_product_reply",
        lambda *_args, **_kwargs: "A customer-facing reply",
    )
    monkeypatch.setattr(
        webhook.requests,
        "post",
        lambda *args, **kwargs: requests_sent.append(args[0])
        or _mock_response({}),
    )

    client = TestClient(main.app)
    payload = _webhook_payload(
        comment_id="unconfirmed-reply",
        text="Price?",
        from_id="buyer-3",
        from_username="buyer_three",
    )

    first = _signed_post(client, payload)
    duplicate = _signed_post(client, payload)

    assert first.status_code == duplicate.status_code == 200
    assert len(requests_sent) == 1
    assert engine.connection.processed["unconfirmed-reply"] == "unknown"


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


def test_current_instagram_comment_status_constraint_excludes_self(
    monkeypatch,
):
    migration = import_module(
        "backend.alembic.versions.20261026_15_create_instagram_processed_comments"
    )
    statements = []

    class Operations:
        def execute(self, statement):
            statements.append(" ".join(str(statement).lower().split()))

    monkeypatch.setattr(migration, "op", Operations())
    migration.upgrade()

    sql = " ".join(statements)
    assert (
        "'processing', 'replied', 'failed', 'skipped', 'unknown'"
    ) in sql
    assert "'self'" not in sql
