import hashlib
import hmac
import json
import os
import secrets
import uuid
from importlib import import_module

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import pytest

import backend.facebook_webhook as fb_webhook
import backend.main as main


DEFAULT_PAGE_ID = uuid.uuid4().hex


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


class FacebookWebhookConnection:
    allowed_comment_statuses = {
        "processing",
        "replied",
        "failed",
        "skipped",
        "unknown",
    }

    def __init__(self):
        self.processed = {}
        self.accounts = {}
        self.posts = {
            "post-100": {
                "product_name": "Honda Civic 2023",
                "selling_price": "28000.00",
                "social_account_id": 1,
            },
            f"{DEFAULT_PAGE_ID}_post-200": {
                "product_name": "Toyota Prado 2024",
                "selling_price": "65000.00",
                "social_account_id": 1,
            },
        }

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement, parameters=None):
        sql = str(statement)
        values = parameters or {}

        if "INSERT INTO public.facebook_processed_comments" in sql:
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
                    f"Status violates the Facebook database constraint: {status}"
                )
            if "DO NOTHING" in sql and comment_id in self.processed:
                return Result(rowcount=0, scalar=None)
            self.processed[comment_id] = status
            return Result(rowcount=1, scalar=comment_id)

        if "UPDATE public.facebook_processed_comments" in sql:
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
                    f"Status violates the Facebook database constraint: {status}"
                )
            self.processed[comment_id] = status
            return Result(rowcount=1)

        if "SELECT p.product_name, p.selling_price" in sql:
            post_id = values.get("post_id")
            alt_post_id = values.get("alt_post_id")
            product = self.posts.get(post_id) or self.posts.get(alt_post_id)
            if (
                product
                and product.get("social_account_id") is not None
                and product["social_account_id"] != values.get("social_account_id")
            ):
                return Result()
            return Result(row=product)

        if "FROM public.social_accounts" in sql:
            if "social_account_id = :id" in sql:
                acc = self.accounts.get(values.get("id"))
                return Result(row=acc)
            if "external_account_id = :page_id" in sql:
                for acc in self.accounts.values():
                    if str(acc.get("external_account_id")) == str(values.get("page_id")):
                        return Result(row=acc)
                return Result()
            return Result(rows=list(self.accounts.values()))

        raise AssertionError(f"Unexpected SQL: {sql}")


class FacebookWebhookEngine:
    def __init__(self):
        self.connection = FacebookWebhookConnection()

    def connect(self):
        return self.connection

    def begin(self):
        return self.connection


def _facebook_payload(
    comment_id,
    text,
    from_id,
    from_name,
    post_id="post-100",
    page_id=DEFAULT_PAGE_ID,
    item="comment",
    verb="add",
):
    return {
        "object": "page",
        "entry": [
            {
                "id": page_id,
                "changes": [
                    {
                        "field": "feed",
                        "value": {
                            "item": item,
                            "verb": verb,
                            "comment_id": comment_id,
                            "post_id": post_id,
                            "message": text,
                            "from": {"id": from_id, "name": from_name},
                        },
                    }
                ],
            }
        ],
    }


def _add_connected_page(
    engine,
    social_account_id,
    page_id,
    username,
    access_token=None,
):
    from backend.token_encryption import encrypt_facebook_token

    token = access_token or secrets.token_urlsafe(24)
    engine.connection.accounts[social_account_id] = {
        "social_account_id": social_account_id,
        "platform": "Facebook",
        "external_account_id": page_id,
        "username": username,
        "access_token_encrypted": encrypt_facebook_token(token),
        "status": 1,
    }
    return token


def _signed_post(client, payload):
    body = json.dumps(payload).encode("utf-8")
    secret = os.environ["FACEBOOK_APP_SECRET"]
    signature = "sha256=" + hmac.new(
        secret.encode("utf-8"),
        body,
        hashlib.sha256,
    ).hexdigest()
    return client.post(
        "/facebook/webhook",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": signature,
        },
    )


def _mock_response(payload, ok=True, status_code=200, headers=None):
    class MockResponse:
        def __init__(self):
            self.ok = ok
            self.status_code = status_code
            self.content = b"content" if payload else b""
            self.headers = headers or {}

        def json(self):
            return payload

    return MockResponse()


def setup_function():
    main.app.dependency_overrides.clear()


def teardown_function():
    main.app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def facebook_webhook_test_environment(monkeypatch):
    monkeypatch.setenv("FACEBOOK_APP_SECRET", secrets.token_hex(32))
    monkeypatch.setenv(
        "INSTAGRAM_TOKEN_ENCRYPTION_KEY",
        Fernet.generate_key().decode("ascii"),
    )
    monkeypatch.delenv("FACEBOOK_TOKEN_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("FACEBOOK_ALLOWED_PAGE_ID", raising=False)
    monkeypatch.delenv("META_PAGE_ID", raising=False)


def test_facebook_webhook_verification(monkeypatch):
    monkeypatch.setenv("META_WEBHOOK_VERIFY_TOKEN", "verify-token-123")
    client = TestClient(main.app)

    valid_generic = client.get(
        "/webhook",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "verify-token-123",
            "hub.challenge": "challenge-abc",
        },
    )
    assert valid_generic.status_code == 200
    assert valid_generic.text == "challenge-abc"

    valid_facebook = client.get(
        "/facebook/webhook",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "verify-token-123",
            "hub.challenge": "challenge-def",
        },
    )
    assert valid_facebook.status_code == 200
    assert valid_facebook.text == "challenge-def"

    invalid_token = client.get(
        "/facebook/webhook",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "wrong-token",
            "hub.challenge": "challenge-xyz",
        },
    )
    assert invalid_token.status_code == 403


def test_valid_customer_comment_generates_ai_reply_and_posts_to_graph_api(
    monkeypatch,
):
    engine = FacebookWebhookEngine()
    page_token = _add_connected_page(
        engine,
        1,
        DEFAULT_PAGE_ID,
        "Page One",
    )
    monkeypatch.setattr(fb_webhook, "engine", engine)
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")

    captured_ai = {}

    def mock_generate(name, price, text):
        captured_ai["name"] = name
        captured_ai["price"] = price
        captured_ai["text"] = text
        return "The Honda Civic 2023 price is 28000.00."

    monkeypatch.setattr(
        fb_webhook,
        "generate_product_reply",
        mock_generate,
    )

    captured_post = {}

    def mock_request(_session, method, url, **kwargs):
        captured_post["method"] = method.upper()
        captured_post["url"] = url
        captured_post["data"] = kwargs.get("data")
        captured_post["timeout"] = kwargs.get("timeout")
        return _mock_response({"id": "reply-comm-777"})

    monkeypatch.setattr(
        fb_webhook.requests.sessions.Session,
        "request",
        mock_request,
    )

    client = TestClient(main.app)
    payload = _facebook_payload(
        comment_id="comm-1",
        text="What is the price of this car?",
        from_id="111123",
        from_name="Customer Jane",
        post_id="post-100",
        page_id=DEFAULT_PAGE_ID,
    )

    response = _signed_post(client, payload)
    assert response.status_code == 200
    assert response.json()["received"] is True
    assert response.json()["comment_events"] == 1

    assert captured_ai["name"] == "Honda Civic 2023"
    assert captured_ai["price"] == "28000.00"
    assert captured_ai["text"] == "What is the price of this car?"

    assert captured_post["method"] == "POST"
    assert captured_post["url"] == (
        "https://graph.facebook.com/v20.0/comm-1/comments"
    )
    assert (
        captured_post["data"]["access_token"]
        == page_token
    )

    assert captured_post["data"] == {
        "message": "The Honda Civic 2023 price is 28000.00. @[111123]",
        "access_token": page_token,
    }
    assert "What is the price of this car?" not in captured_post["data"]["message"]
    assert engine.connection.processed["comm-1"] == "replied"
    assert engine.connection.processed["reply-comm-777"] == "skipped"


def test_customer_comment_matches_prefixed_post_id(monkeypatch):
    engine = FacebookWebhookEngine()
    _add_connected_page(engine, 1, DEFAULT_PAGE_ID, "Page One")
    monkeypatch.setattr(fb_webhook, "engine", engine)
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")

    monkeypatch.setattr(
        fb_webhook,
        "generate_product_reply",
        lambda n, p, t: "Toyota Prado price is 65000.00.",
    )
    monkeypatch.setattr(
        fb_webhook.requests,
        "post",
        lambda url, data=None, timeout=None: _mock_response({"id": "reply-888"}),
    )

    client = TestClient(main.app)
    payload = _facebook_payload(
        comment_id="comm-2",
        text="Available?",
        from_id="111456",
        from_name="Customer Mark",
        post_id="post-200",
        page_id=DEFAULT_PAGE_ID,
    )

    response = _signed_post(client, payload)
    assert response.status_code == 200
    assert engine.connection.processed["comm-2"] == "replied"
    assert engine.connection.processed["reply-888"] == "skipped"


def test_self_reply_protection_ignores_own_comments(monkeypatch):
    engine = FacebookWebhookEngine()
    _add_connected_page(engine, 1, DEFAULT_PAGE_ID, "Page One")
    monkeypatch.setattr(fb_webhook, "engine", engine)

    ai_called = []
    monkeypatch.setattr(
        fb_webhook,
        "generate_product_reply",
        lambda n, p, t: ai_called.append(True) or "Reply",
    )

    client = TestClient(main.app)
    payload = _facebook_payload(
        comment_id="comm-self",
        text="Thanks for contacting us!",
        from_id=DEFAULT_PAGE_ID,
        from_name="Dealership Page",
        post_id="post-100",
        page_id=DEFAULT_PAGE_ID,
    )

    response = _signed_post(client, payload)
    assert response.status_code == 200
    assert engine.connection.processed["comm-self"] == "skipped"
    assert ai_called == []


def test_missing_commenter_id_is_skipped_without_a_reply(monkeypatch):
    engine = FacebookWebhookEngine()
    _add_connected_page(engine, 1, DEFAULT_PAGE_ID, "Page One")
    monkeypatch.setattr(fb_webhook, "engine", engine)
    post_calls = []
    monkeypatch.setattr(
        fb_webhook.requests,
        "post",
        lambda *args, **kwargs: post_calls.append(True)
        or _mock_response({"id": "unexpected-reply"}),
    )
    client = TestClient(main.app)
    payload = _facebook_payload(
        comment_id="missing-commenter-id",
        text="Price?",
        from_id=None,
        from_name="Customer",
    )

    response = _signed_post(client, payload)

    assert response.status_code == 200
    assert engine.connection.processed["missing-commenter-id"] == "skipped"
    assert post_calls == []


def test_duplicate_comment_processed_only_once(monkeypatch):
    engine = FacebookWebhookEngine()
    _add_connected_page(engine, 1, DEFAULT_PAGE_ID, "Page One")
    monkeypatch.setattr(fb_webhook, "engine", engine)
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")

    post_calls = []
    monkeypatch.setattr(
        fb_webhook,
        "generate_product_reply",
        lambda n, p, t: "Reply",
    )
    monkeypatch.setattr(
        fb_webhook.requests,
        "post",
        lambda url, data=None, timeout=None: post_calls.append(url)
        or _mock_response({"id": "reply-1"}),
    )

    client = TestClient(main.app)
    payload = _facebook_payload(
        comment_id="comm-dup",
        text="Price please",
        from_id="111001",
        from_name="User",
    )

    first = _signed_post(client, payload)
    second = _signed_post(client, payload)

    assert first.status_code == 200
    assert second.status_code == 200
    assert len(post_calls) == 1


def test_unknown_facebook_post_marked_skipped(monkeypatch):
    engine = FacebookWebhookEngine()
    _add_connected_page(engine, 1, DEFAULT_PAGE_ID, "Page One")
    monkeypatch.setattr(fb_webhook, "engine", engine)

    ai_called = []
    monkeypatch.setattr(
        fb_webhook,
        "generate_product_reply",
        lambda n, p, t: ai_called.append(True) or "Reply",
    )

    client = TestClient(main.app)
    payload = _facebook_payload(
        comment_id="comm-unknown",
        text="Interested",
        from_id="111001",
        from_name="User",
        post_id="post-nonexistent",
    )

    response = _signed_post(client, payload)
    assert response.status_code == 200
    assert engine.connection.processed["comm-unknown"] == "skipped"
    assert ai_called == []


def test_empty_facebook_comment_text_marked_skipped(monkeypatch):
    engine = FacebookWebhookEngine()
    _add_connected_page(engine, 1, DEFAULT_PAGE_ID, "Page One")
    monkeypatch.setattr(fb_webhook, "engine", engine)

    ai_called = []
    monkeypatch.setattr(
        fb_webhook,
        "generate_product_reply",
        lambda n, p, t: ai_called.append(True) or "Reply",
    )

    client = TestClient(main.app)
    payload = _facebook_payload(
        comment_id="comm-empty",
        text="   ",
        from_id="111001",
        from_name="User",
    )

    response = _signed_post(client, payload)
    assert response.status_code == 200
    assert engine.connection.processed["comm-empty"] == "skipped"
    assert ai_called == []


def test_ollama_read_timeout_logs_safely_and_marks_comment_failed(
    monkeypatch,
    caplog,
):
    engine = FacebookWebhookEngine()
    page_token = _add_connected_page(engine, 1, DEFAULT_PAGE_ID, "Page One")
    monkeypatch.setattr(fb_webhook, "engine", engine)

    def mock_generate_fail(n, p, t):
        raise fb_webhook.requests.ReadTimeout(
            "private-ollama-diagnostic-must-not-be-logged"
        )

    monkeypatch.setattr(
        fb_webhook,
        "generate_product_reply",
        mock_generate_fail,
    )

    post_called = []
    monkeypatch.setattr(
        fb_webhook.requests,
        "post",
        lambda url, data=None, timeout=None: post_called.append(True)
        or _mock_response({"id": "r1"}),
    )

    client = TestClient(main.app)
    payload = _facebook_payload(
        comment_id="comm-fail",
        text="Hello",
        from_id="111001",
        from_name="User",
    )

    response = _signed_post(client, payload)
    assert response.status_code == 200
    assert engine.connection.processed["comm-fail"] == "failed"
    assert post_called == []
    assert "comment_id=comm-fail" in caplog.text
    assert "error_type=ReadTimeout" in caplog.text
    assert page_token not in caplog.text
    assert "private-ollama-diagnostic-must-not-be-logged" not in caplog.text
    assert "Hello" not in caplog.text


def test_graph_api_failure_logs_safe_diagnostics_and_marks_comment_failed(
    monkeypatch,
    caplog,
):
    engine = FacebookWebhookEngine()
    page_token = _add_connected_page(engine, 1, DEFAULT_PAGE_ID, "Page One")
    monkeypatch.setattr(fb_webhook, "engine", engine)
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")

    monkeypatch.setattr(
        fb_webhook,
        "generate_product_reply",
        lambda n, p, t: "Reply",
    )
    monkeypatch.setattr(
        fb_webhook.requests,
        "post",
        lambda url, data=None, timeout=None: _mock_response(
            {
                "error": {
                    "message": "private-diagnostic-must-not-be-logged",
                    "type": "OAuthException",
                    "code": 200,
                    "error_subcode": 10,
                }
            },
            ok=False,
            status_code=403,
        ),
    )

    client = TestClient(main.app)
    payload = _facebook_payload(
        comment_id="comm-api-fail",
        text="Hello",
        from_id="111001",
        from_name="User",
    )

    response = _signed_post(client, payload)
    assert response.status_code == 200
    assert engine.connection.processed["comm-api-fail"] == "failed"
    assert "http_status=403" in caplog.text
    assert "graph_error_code=200" in caplog.text
    assert "graph_error_subcode=10" in caplog.text
    assert "graph_error_type=OAuthException" in caplog.text
    assert page_token not in caplog.text
    assert "private-diagnostic-must-not-be-logged" not in caplog.text


def test_connect_timeout_is_retried_once(monkeypatch):
    engine = FacebookWebhookEngine()
    _add_connected_page(engine, 1, DEFAULT_PAGE_ID, "Page One")
    monkeypatch.setattr(fb_webhook, "engine", engine)
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")
    monkeypatch.setattr(fb_webhook, "generate_product_reply", lambda *_: "Reply")
    calls = []

    def mock_post(url, data=None, timeout=None):
        calls.append(url)
        if len(calls) == 1:
            raise fb_webhook.requests.ConnectTimeout()
        return _mock_response({"id": "reply-after-connect-timeout"})

    monkeypatch.setattr(fb_webhook.requests, "post", mock_post)
    response = _signed_post(
        TestClient(main.app),
        _facebook_payload(
            comment_id="connect-timeout-comment",
            text="Price?",
            from_id="222000",
            from_name="Customer",
        ),
    )

    assert response.status_code == 200
    assert calls == [
        "https://graph.facebook.com/v20.0/connect-timeout-comment/comments"
    ] * 2
    assert engine.connection.processed["connect-timeout-comment"] == "replied"


def test_rate_limit_is_retried_once_after_retry_after(monkeypatch):
    engine = FacebookWebhookEngine()
    _add_connected_page(engine, 1, DEFAULT_PAGE_ID, "Page One")
    monkeypatch.setattr(fb_webhook, "engine", engine)
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")
    monkeypatch.setattr(fb_webhook, "generate_product_reply", lambda *_: "Reply")
    calls = []

    def mock_post(url, data=None, timeout=None):
        calls.append(url)
        if len(calls) == 1:
            return _mock_response(
                {"error": {"message": "Rate limit"}},
                ok=False,
                status_code=429,
                headers={"Retry-After": "0"},
            )
        return _mock_response({"id": "reply-after-rate-limit"})

    monkeypatch.setattr(fb_webhook.requests, "post", mock_post)
    response = _signed_post(
        TestClient(main.app),
        _facebook_payload(
            comment_id="rate-limit-comment",
            text="Price?",
            from_id="222000",
            from_name="Customer",
        ),
    )

    assert response.status_code == 200
    assert len(calls) == 2
    assert engine.connection.processed["rate-limit-comment"] == "replied"


def test_ambiguous_graph_failure_is_not_retried_or_duplicated(monkeypatch):
    engine = FacebookWebhookEngine()
    _add_connected_page(engine, 1, DEFAULT_PAGE_ID, "Page One")
    monkeypatch.setattr(fb_webhook, "engine", engine)
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")
    monkeypatch.setattr(fb_webhook, "generate_product_reply", lambda *_: "Reply")
    calls = []

    def mock_post(url, data=None, timeout=None):
        calls.append(url)
        return _mock_response(
            {"error": {"message": "Temporary upstream failure"}},
            ok=False,
            status_code=503,
        )

    monkeypatch.setattr(fb_webhook.requests, "post", mock_post)
    client = TestClient(main.app)
    payload = _facebook_payload(
        comment_id="ambiguous-comment",
        text="Price?",
        from_id="222000",
        from_name="Customer",
    )
    first = _signed_post(client, payload)
    second = _signed_post(client, payload)

    assert first.status_code == second.status_code == 200
    assert len(calls) == 1
    assert engine.connection.processed["ambiguous-comment"] == "unknown"


def test_missing_reply_id_is_unknown_and_not_retried(monkeypatch):
    engine = FacebookWebhookEngine()
    _add_connected_page(engine, 1, DEFAULT_PAGE_ID, "Page One")
    monkeypatch.setattr(fb_webhook, "engine", engine)
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")
    monkeypatch.setattr(fb_webhook, "generate_product_reply", lambda *_: "Reply")
    calls = []
    monkeypatch.setattr(
        fb_webhook.requests,
        "post",
        lambda url, data=None, timeout=None: calls.append(url)
        or _mock_response({"success": True}),
    )
    client = TestClient(main.app)
    payload = _facebook_payload(
        comment_id="missing-reply-id",
        text="Price?",
        from_id="222000",
        from_name="Customer",
    )

    first = _signed_post(client, payload)
    duplicate = _signed_post(client, payload)

    assert first.status_code == duplicate.status_code == 200
    assert len(calls) == 1
    assert engine.connection.processed["missing-reply-id"] == "unknown"


def test_unconnected_page_is_not_processed(monkeypatch):
    engine = FacebookWebhookEngine()
    monkeypatch.setattr(fb_webhook, "engine", engine)

    ai_called = []
    monkeypatch.setattr(
        fb_webhook,
        "generate_product_reply",
        lambda n, p, t: ai_called.append(True) or "Reply",
    )

    client = TestClient(main.app)
    payload = _facebook_payload(
        comment_id="comm-no-token",
        text="Price?",
        from_id="111001",
        from_name="User",
    )

    response = _signed_post(client, payload)
    assert response.status_code == 200
    assert response.json()["comment_events"] == 0
    assert "comm-no-token" not in engine.connection.processed
    assert ai_called == []


def test_comment_reply_supports_multiple_connected_pages(monkeypatch):
    engine = FacebookWebhookEngine()
    monkeypatch.setattr(fb_webhook, "engine", engine)
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")

    page_one_id = uuid.uuid4().hex
    page_two_id = uuid.uuid4().hex
    page_one_token = _add_connected_page(
        engine,
        1,
        page_one_id,
        "Auto Demo Lab",
    )
    page_two_token = _add_connected_page(
        engine,
        2,
        page_two_id,
        "Second Page",
    )
    engine.connection.posts["post-page-one"] = {
        "product_name": "Vehicle One",
        "selling_price": "45000.00",
        "social_account_id": 1,
    }
    engine.connection.posts["post-page-two"] = {
        "product_name": "Vehicle Two",
        "selling_price": "38000.00",
        "social_account_id": 2,
    }

    monkeypatch.setattr(
        fb_webhook,
        "generate_product_reply",
        lambda name, price, text: f"{name} costs {price}.",
    )

    captured_posts = []

    def mock_post(url, data=None, timeout=None):
        captured_posts.append({"url": url, "data": data})
        return _mock_response({"id": "reply-" + str(len(captured_posts))})

    monkeypatch.setattr(fb_webhook.requests, "post", mock_post)

    client = TestClient(main.app)
    first = _signed_post(
        client,
        _facebook_payload(
            comment_id="comment-page-one",
            text="Is this available?",
            from_id="222001",
            from_name="Customer One",
            post_id="post-page-one",
            page_id=page_one_id,
        ),
    )
    second = _signed_post(
        client,
        _facebook_payload(
            comment_id="comment-page-two",
            text="What is the price?",
            from_id="222002",
            from_name="Customer Two",
            post_id="post-page-two",
            page_id=page_two_id,
        ),
    )

    assert first.status_code == second.status_code == 200
    assert first.json()["comment_events"] == second.json()["comment_events"] == 1
    assert [post["data"]["access_token"] for post in captured_posts] == [
        page_one_token,
        page_two_token,
    ]
    assert [post["url"] for post in captured_posts] == [
        "https://graph.facebook.com/v20.0/comment-page-one/comments",
        "https://graph.facebook.com/v20.0/comment-page-two/comments",
    ]
    assert engine.connection.processed["comment-page-one"] == "replied"
    assert engine.connection.processed["comment-page-two"] == "replied"


def test_post_mapping_for_another_page_is_not_used(monkeypatch):
    engine = FacebookWebhookEngine()
    monkeypatch.setattr(fb_webhook, "engine", engine)
    page_two_id = uuid.uuid4().hex
    _add_connected_page(engine, 1, DEFAULT_PAGE_ID, "Page One")
    _add_connected_page(engine, 2, page_two_id, "Page Two")
    engine.connection.posts["post-owned-by-page-one"] = {
        "product_name": "Page One Vehicle",
        "selling_price": "45000.00",
        "social_account_id": 1,
    }

    ai_called = []
    monkeypatch.setattr(
        fb_webhook,
        "generate_product_reply",
        lambda n, p, t: ai_called.append(True) or "Reply",
    )
    client = TestClient(main.app)
    response = _signed_post(
        client,
        _facebook_payload(
            comment_id="cross-page-comment",
            text="Price?",
            from_id="222000",
            from_name="Customer",
            post_id="post-owned-by-page-one",
            page_id=page_two_id,
        ),
    )

    assert response.status_code == 200
    assert engine.connection.processed["cross-page-comment"] == "skipped"
    assert ai_called == []


def test_comment_reply_resolves_page_from_event_when_post_lacks_social_account_id(
    monkeypatch,
):
    engine = FacebookWebhookEngine()
    monkeypatch.setattr(fb_webhook, "engine", engine)
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")

    page_token = _add_connected_page(
        engine,
        1,
        DEFAULT_PAGE_ID,
        "Page One",
    )

    # Legacy post without social_account_id
    engine.connection.posts["post-legacy-1"] = {
        "product_name": "BMW 3 Series",
        "selling_price": "38000.00",
        "social_account_id": None,
    }

    monkeypatch.setattr(
        fb_webhook,
        "generate_product_reply",
        lambda name, price, text: "The BMW 3 Series price is 38000.00.",
    )

    captured_post = {}

    def mock_post(url, data=None, timeout=None):
        captured_post["url"] = url
        captured_post["data"] = data
        return _mock_response({"id": "reply-comm-legacy"})

    monkeypatch.setattr(fb_webhook.requests, "post", mock_post)

    client = TestClient(main.app)
    payload = _facebook_payload(
        comment_id="comm-bmw-1",
        text="What year is this?",
        from_id="111789",
        from_name="Customer Alice",
        post_id="post-legacy-1",
        page_id=DEFAULT_PAGE_ID,
    )

    response = _signed_post(client, payload)
    assert response.status_code == 200

    assert captured_post["data"]["access_token"] == page_token
    assert engine.connection.processed["comm-bmw-1"] == "replied"


def test_facebook_processed_comments_migration(monkeypatch):
    migration = import_module(
        "backend.alembic.versions.20261023_16_create_facebook_processed_comments"
    )
    calls = []

    class Operations:
        def __getattr__(self, name):
            def record(*args, **kwargs):
                calls.append((name, args, kwargs))

            return record

    monkeypatch.setattr(migration, "op", Operations())
    migration.upgrade()

    create_table = next(call for call in calls if call[0] == "create_table")
    assert create_table[1][0] == "facebook_processed_comments"
    columns = [col.name for col in create_table[1][1:]]
    assert "comment_id" in columns
    assert "status" in columns
    assert "created_at" in columns
    assert "updated_at" in columns


def test_facebook_comment_status_migration_reconciles_legacy_states(
    monkeypatch,
):
    migration = import_module(
        "backend.alembic.versions.20261201_45_facebook_comment_statuses"
    )
    statements = []

    class Operations:
        def execute(self, statement):
            statements.append(" ".join(str(statement).lower().split()))

    monkeypatch.setattr(migration, "op", Operations())

    migration.upgrade()

    sql = " ".join(statements)
    assert "set status = 'replied'" in sql and "where status = 'sent'" in sql
    assert "set status = 'skipped'" in sql and "where status = 'self'" in sql
    assert "ck_facebook_processed_comments_status" in sql
    assert (
        "'processing', 'replied', 'failed', 'skipped', 'unknown'"
    ) in sql
    with pytest.raises(RuntimeError, match="forward-only"):
        migration.downgrade()


def test_facebook_webhook_endpoint_hmac_sha256_authentication(monkeypatch):
    monkeypatch.setattr(fb_webhook, "engine", FacebookWebhookEngine())
    client = TestClient(main.app)

    payload = _facebook_payload(
        comment_id="comm-sig-1",
        text="Any discount?",
        from_id="cust-sig",
        from_name="Signature User",
        page_id=DEFAULT_PAGE_ID,
        item="post",
    )
    raw_body = json.dumps(payload).encode("utf-8")
    secret = os.environ["FACEBOOK_APP_SECRET"]

    # 1. Missing signature header
    res_missing = client.post(
        "/facebook/webhook",
        content=raw_body,
        headers={"Content-Type": "application/json"},
    )
    assert res_missing.status_code == 403
    assert res_missing.json()["detail"] == "Invalid Facebook webhook signature"

    # 2. Invalid signature header
    res_invalid = client.post(
        "/facebook/webhook",
        content=raw_body,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": "sha256=0000000000000000000000000000000000000000000000000000000000000000",
        },
    )
    assert res_invalid.status_code == 403

    # 3. Valid signature header
    valid_sig = "sha256=" + hmac.new(
        secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    res_valid = client.post(
        "/facebook/webhook",
        content=raw_body,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": valid_sig,
        },
    )
    assert res_valid.status_code == 200
    assert res_valid.json()["received"] is True


def test_missing_app_secret_fails_closed(monkeypatch):
    monkeypatch.delenv("FACEBOOK_APP_SECRET", raising=False)
    monkeypatch.delenv("META_APP_SECRET", raising=False)
    assert not fb_webhook.verify_facebook_signature(b"payload", None)


def test_legacy_webhook_does_not_process_facebook_comments(monkeypatch):
    engine = FacebookWebhookEngine()
    _add_connected_page(engine, 1, DEFAULT_PAGE_ID, "Page One")
    monkeypatch.setattr(fb_webhook, "engine", engine)

    ai_called = []
    monkeypatch.setattr(
        fb_webhook,
        "generate_product_reply",
        lambda n, p, t: ai_called.append(True) or "Reply",
    )
    response = TestClient(main.app).post(
        "/webhook",
        json=_facebook_payload(
            comment_id="legacy-route-comment",
            text="Price?",
            from_id="222000",
            from_name="Customer",
        ),
    )

    assert response.status_code == 200
    assert response.json()["processed"] == 0
    assert "legacy-route-comment" not in engine.connection.processed
    assert ai_called == []
