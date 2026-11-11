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
        self.accounts = {}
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
    monkeypatch.delenv("FACEBOOK_APP_SECRET", raising=False)
    monkeypatch.delenv("META_APP_SECRET", raising=False)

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


def test_comment_reply_uses_page_associated_with_original_post(monkeypatch):
    import backend.token_encryption as token_encryption
    engine = FacebookWebhookEngine()
    monkeypatch.setattr(fb_webhook, "engine", engine)
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")

    enc1 = token_encryption.encrypt_facebook_token("token-auto-demo-page1")
    enc2 = token_encryption.encrypt_facebook_token("token-other-business-page2")

    # 2 Pages connected in CRM
    engine.connection.accounts[1] = {
        "social_account_id": 1,
        "platform": "Facebook",
        "external_account_id": "1340789112459315",
        "username": "Auto Demo Lab",
        "access_token_encrypted": enc1,
        "status": 1,
    }
    engine.connection.accounts[2] = {
        "social_account_id": 2,
        "platform": "Facebook",
        "external_account_id": "9999999999999999",
        "username": "Other Business",
        "access_token_encrypted": enc2,
        "status": 1,
    }

    # Post is explicitly mapped to Auto Demo Lab (social_account_id=1)
    engine.connection.posts["post-vehicle-1"] = {
        "product_name": "Tesla Model Y 2024",
        "selling_price": "45000.00",
        "social_account_id": 1,
    }

    monkeypatch.setattr(
        fb_webhook,
        "generate_product_reply",
        lambda name, price, text: "The Tesla Model Y 2024 price is 45000.00.",
    )

    captured_post = {}

    def mock_post(url, data=None, timeout=None):
        captured_post["url"] = url
        captured_post["data"] = data
        return _mock_response({"id": "reply-comm-auto-demo"})

    monkeypatch.setattr(fb_webhook.requests, "post", mock_post)

    client = TestClient(main.app)
    payload = _facebook_payload(
        comment_id="comm-tesla-1",
        text="Is this available?",
        from_id="cust-456",
        from_name="Customer Bob",
        post_id="post-vehicle-1",
        page_id="1340789112459315",
    )

    response = client.post("/webhook", json=payload)
    assert response.status_code == 200
    assert response.json()["comment_events"] == 1

    # Verify the reply strictly used Auto Demo Lab's token, never the other Page's token
    assert captured_post["data"]["access_token"] == "token-auto-demo-page1"
    assert engine.connection.processed["comm-tesla-1"] == "sent"


def test_comment_reply_resolves_page_from_event_when_post_lacks_social_account_id(
    monkeypatch,
):
    import backend.token_encryption as token_encryption
    engine = FacebookWebhookEngine()
    monkeypatch.setattr(fb_webhook, "engine", engine)
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")

    enc = token_encryption.encrypt_facebook_token("token-auto-demo-page1")
    engine.connection.accounts[1] = {
        "social_account_id": 1,
        "platform": "Facebook",
        "external_account_id": "1340789112459315",
        "username": "Auto Demo Lab",
        "access_token_encrypted": enc,
        "status": 1,
    }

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
        from_id="cust-789",
        from_name="Customer Alice",
        post_id="post-legacy-1",
        page_id="1340789112459315",
    )

    response = client.post("/webhook", json=payload)
    assert response.status_code == 200

    # Resolved via event["page_id"] matching Auto Demo Lab's external_account_id
    assert captured_post["data"]["access_token"] == "token-auto-demo-page1"
    assert engine.connection.processed["comm-bmw-1"] == "sent"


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


def test_facebook_webhook_endpoint_hmac_sha256_authentication(monkeypatch):
    import hashlib
    import hmac
    import json

    secret = "meta-test-secret-4321"
    monkeypatch.setenv("FACEBOOK_APP_SECRET", secret)
    monkeypatch.setattr(fb_webhook, "engine", FacebookWebhookEngine())
    client = TestClient(main.app)

    payload = _facebook_payload(
        comment_id="comm-sig-1",
        text="Any discount?",
        from_id="cust-sig",
        from_name="Signature User",
        page_id="1340789112459315",
    )
    raw_body = json.dumps(payload).encode("utf-8")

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
    valid_sig = "sha256=" + hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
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


def test_facebook_webhook_restricts_automated_replies_strictly_to_auto_demo_lab(
    monkeypatch,
):
    import hashlib
    import hmac
    import json
    import backend.token_encryption as token_encryption

    secret = "meta-test-secret-4321"
    monkeypatch.setenv("FACEBOOK_APP_SECRET", secret)
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")

    engine = FacebookWebhookEngine()
    monkeypatch.setattr(fb_webhook, "engine", engine)

    enc_auto = token_encryption.encrypt_facebook_token("token-auto-demo-lab")
    enc_other = token_encryption.encrypt_facebook_token("token-other-business")

    # Configure 2 connected pages in DB: Auto Demo Lab and Another Business Page
    engine.connection.accounts[1] = {
        "social_account_id": 1,
        "platform": "Facebook",
        "external_account_id": "1340789112459315",
        "username": "Auto Demo Lab",
        "access_token_encrypted": enc_auto,
        "status": 1,
    }
    engine.connection.accounts[2] = {
        "social_account_id": 2,
        "platform": "Facebook",
        "external_account_id": "669158946280716",
        "username": "Other Business Page",
        "access_token_encrypted": enc_other,
        "status": 1,
    }

    engine.connection.posts["post-lambo-1"] = {
        "product_name": "Lamborghini Uruz",
        "selling_price": "55000000.00",
        "social_account_id": 1,
    }

    monkeypatch.setattr(
        fb_webhook,
        "generate_product_reply",
        lambda name, price, text: "Lamborghini Uruz is in stock for 55000000.00.",
    )

    captured_replies = []

    def mock_post(url, data=None, timeout=None):
        captured_replies.append({"url": url, "data": data})
        return _mock_response({"id": "reply-auto-1"})

    monkeypatch.setattr(fb_webhook.requests, "post", mock_post)
    client = TestClient(main.app)

    # 1. Incoming comment on OTHER business page (669158946280716) -> Must be IGNORED
    other_payload = _facebook_payload(
        comment_id="comm-other-page-999",
        text="Is this car available?",
        from_id="cust-other",
        from_name="Other User",
        post_id="post-lambo-1",
        page_id="669158946280716",
    )
    raw_other = json.dumps(other_payload).encode("utf-8")
    sig_other = "sha256=" + hmac.new(secret.encode("utf-8"), raw_other, hashlib.sha256).hexdigest()

    res_other = client.post(
        "/facebook/webhook",
        content=raw_other,
        headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig_other},
    )
    assert res_other.status_code == 200
    assert res_other.json()["comment_events"] == 0
    # Must NOT be processed or sent
    assert "comm-other-page-999" not in engine.connection.processed
    assert len(captured_replies) == 0

    # 2. Incoming comment on AUTO DEMO LAB (1340789112459315) -> Must be PROCESSED
    auto_payload = _facebook_payload(
        comment_id="comm-auto-demo-111",
        text="Is it available ?",
        from_id="cust-auto",
        from_name="Real Customer",
        post_id="post-lambo-1",
        page_id="1340789112459315",
    )
    raw_auto = json.dumps(auto_payload).encode("utf-8")
    sig_auto = "sha256=" + hmac.new(secret.encode("utf-8"), raw_auto, hashlib.sha256).hexdigest()

    res_auto = client.post(
        "/facebook/webhook",
        content=raw_auto,
        headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig_auto},
    )
    assert res_auto.status_code == 200
    assert res_auto.json()["comment_events"] == 1
    assert engine.connection.processed["comm-auto-demo-111"] == "sent"
    assert len(captured_replies) == 1
    assert captured_replies[0]["data"]["access_token"] == "token-auto-demo-lab"
