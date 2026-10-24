from importlib import import_module
from fastapi.testclient import TestClient

import backend.facebook_webhook as fb_webhook
import backend.main as main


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
    def __init__(self):
        self.processed = {}
        self.posts = {
            "post-100": {
                "product_name": "Honda Civic 2023",
                "selling_price": "28000.00",
            },
            "page-999_post-200": {
                "product_name": "Toyota Prado 2024",
                "selling_price": "65000.00",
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

        if "UPDATE public.facebook_processed_comments" in sql:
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
            post_id = values.get("post_id")
            alt_post_id = values.get("alt_post_id")
            product = self.posts.get(post_id) or self.posts.get(alt_post_id)
            return Result(row=product)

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
    page_id="page-999",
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


def _mock_response(payload, ok=True, status_code=200):
    class MockResponse:
        def __init__(self):
            self.ok = ok
            self.status_code = status_code
            self.content = b"content" if payload else b""

        def json(self):
            return payload

    return MockResponse()


def setup_function():
    main.app.dependency_overrides.clear()


def teardown_function():
    main.app.dependency_overrides.clear()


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
    monkeypatch.setattr(fb_webhook, "engine", engine)
    monkeypatch.setenv("META_PAGE_ACCESS_TOKEN", "test-page-access-token")
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")
    monkeypatch.setenv("META_PAGE_ID", "page-999")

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

    def mock_post(url, data=None, timeout=None):
        captured_post["url"] = url
        captured_post["data"] = data
        captured_post["timeout"] = timeout
        return _mock_response({"id": "reply-comm-777"})

    monkeypatch.setattr(fb_webhook.requests, "post", mock_post)

    client = TestClient(main.app)
    payload = _facebook_payload(
        comment_id="comm-1",
        text="What is the price of this car?",
        from_id="cust-123",
        from_name="Customer Jane",
        post_id="post-100",
        page_id="page-999",
    )

    response = client.post("/webhook", json=payload)
    assert response.status_code == 200
    assert response.json()["received"] is True
    assert response.json()["comment_events"] == 1

    assert captured_ai["name"] == "Honda Civic 2023"
    assert captured_ai["price"] == "28000.00"
    assert captured_ai["text"] == "What is the price of this car?"

    assert (
        captured_post["url"]
        == "https://graph.facebook.com/v20.0/comm-1/comments"
    )
    assert (
        captured_post["data"]["message"]
        == "The Honda Civic 2023 price is 28000.00."
    )
    assert (
        captured_post["data"]["access_token"]
        == "test-page-access-token"
    )

    assert engine.connection.processed["comm-1"] == "sent"
    assert engine.connection.processed["reply-comm-777"] == "self"


def test_customer_comment_matches_prefixed_post_id(monkeypatch):
    engine = FacebookWebhookEngine()
    monkeypatch.setattr(fb_webhook, "engine", engine)
    monkeypatch.setenv("META_PAGE_ACCESS_TOKEN", "test-page-access-token")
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
        from_id="cust-456",
        from_name="Customer Mark",
        post_id="post-200",
        page_id="page-999",
    )

    response = client.post("/facebook/webhook", json=payload)
    assert response.status_code == 200
    assert engine.connection.processed["comm-2"] == "sent"
    assert engine.connection.processed["reply-888"] == "self"


def test_self_reply_protection_ignores_own_comments(monkeypatch):
    engine = FacebookWebhookEngine()
    monkeypatch.setattr(fb_webhook, "engine", engine)
    monkeypatch.setenv("META_PAGE_ID", "page-999")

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
        from_id="page-999",
        from_name="Dealership Page",
        post_id="post-100",
        page_id="page-999",
    )

    response = client.post("/webhook", json=payload)
    assert response.status_code == 200
    assert engine.connection.processed["comm-self"] == "self"
    assert ai_called == []


def test_duplicate_comment_processed_only_once(monkeypatch):
    engine = FacebookWebhookEngine()
    monkeypatch.setattr(fb_webhook, "engine", engine)
    monkeypatch.setenv("META_PAGE_ACCESS_TOKEN", "test-token")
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
        from_id="cust-1",
        from_name="User",
    )

    first = client.post("/webhook", json=payload)
    second = client.post("/webhook", json=payload)

    assert first.status_code == 200
    assert second.status_code == 200
    assert len(post_calls) == 1


def test_unknown_facebook_post_marked_skipped(monkeypatch):
    engine = FacebookWebhookEngine()
    monkeypatch.setattr(fb_webhook, "engine", engine)
    monkeypatch.setenv("META_PAGE_ACCESS_TOKEN", "test-token")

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
        from_id="cust-1",
        from_name="User",
        post_id="post-nonexistent",
    )

    response = client.post("/webhook", json=payload)
    assert response.status_code == 200
    assert engine.connection.processed["comm-unknown"] == "skipped"
    assert ai_called == []


def test_empty_facebook_comment_text_marked_skipped(monkeypatch):
    engine = FacebookWebhookEngine()
    monkeypatch.setattr(fb_webhook, "engine", engine)
    monkeypatch.setenv("META_PAGE_ACCESS_TOKEN", "test-token")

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
        from_id="cust-1",
        from_name="User",
    )

    response = client.post("/webhook", json=payload)
    assert response.status_code == 200
    assert engine.connection.processed["comm-empty"] == "skipped"
    assert ai_called == []


def test_ollama_failure_marks_comment_failed(monkeypatch):
    engine = FacebookWebhookEngine()
    monkeypatch.setattr(fb_webhook, "engine", engine)
    monkeypatch.setenv("META_PAGE_ACCESS_TOKEN", "test-token")

    def mock_generate_fail(n, p, t):
        raise RuntimeError("Ollama connection error")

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
        from_id="cust-1",
        from_name="User",
    )

    response = client.post("/webhook", json=payload)
    assert response.status_code == 200
    assert engine.connection.processed["comm-fail"] == "failed"
    assert post_called == []


def test_graph_api_failure_marks_comment_failed(monkeypatch):
    engine = FacebookWebhookEngine()
    monkeypatch.setattr(fb_webhook, "engine", engine)
    monkeypatch.setenv("META_PAGE_ACCESS_TOKEN", "test-token")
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
            {"error": {"message": "Permissions error", "code": 200}},
            ok=False,
            status_code=403,
        ),
    )

    client = TestClient(main.app)
    payload = _facebook_payload(
        comment_id="comm-api-fail",
        text="Hello",
        from_id="cust-1",
        from_name="User",
    )

    response = client.post("/webhook", json=payload)
    assert response.status_code == 200
    assert engine.connection.processed["comm-api-fail"] == "failed"


def test_missing_access_token_marks_comment_failed(monkeypatch):
    engine = FacebookWebhookEngine()
    monkeypatch.setattr(fb_webhook, "engine", engine)
    monkeypatch.delenv("META_PAGE_ACCESS_TOKEN", raising=False)

    monkeypatch.setattr(
        fb_webhook,
        "generate_product_reply",
        lambda n, p, t: "Reply",
    )

    client = TestClient(main.app)
    payload = _facebook_payload(
        comment_id="comm-no-token",
        text="Price?",
        from_id="cust-1",
        from_name="User",
    )

    response = client.post("/webhook", json=payload)
    assert response.status_code == 200
    assert engine.connection.processed["comm-no-token"] == "failed"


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
