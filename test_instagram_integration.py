from datetime import datetime, timedelta, timezone
import asyncio
from importlib import import_module
from urllib.parse import parse_qs, urlparse

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import backend.instagram_integration as instagram
import backend.main as main
import backend.token_encryption as token_encryption


ADMIN = {
    "user_id": 5,
    "first_name": "Admin",
    "last_name": "User",
    "email": "admin@example.com",
    "phone": None,
    "user_type_id": 1,
    "status": 1,
}
KEY = Fernet.generate_key().decode("ascii")


class Result:
    def __init__(self, rows=None, row=None, rowcount=0):
        self.rows = rows or []
        self.row = row
        self.rowcount = rowcount

    def mappings(self):
        return self

    def all(self):
        return self.rows

    def first(self):
        return self.row


class IntegrationConnection:
    def __init__(self):
        self.states = {}
        self.accounts = {}
        self.posts = {}
        self.social_post_update_sql = None
        self.products = {10: "Fortuner", 11: "Dining table"}
        self.next_account_id = 1
        self.next_post_id = 1

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement, parameters=None):
        sql = str(statement)
        values = parameters or {}
        if "DELETE FROM public.instagram_oauth_states" in sql:
            if "RETURNING admin_user_id" not in sql:
                self.states = {
                    key: value for key, value in self.states.items()
                    if value["expires_at"] > datetime.now(timezone.utc)
                }
                return Result()
            state = self.states.pop(values["state_hash"], None)
            if state and state["expires_at"] > datetime.now(timezone.utc):
                return Result(row={"admin_user_id": state["admin_user_id"]})
            return Result()
        if "INSERT INTO public.instagram_oauth_states" in sql:
            self.states[values["state_hash"]] = {
                "admin_user_id": values["admin_id"],
                "expires_at": values["expires_at"],
            }
            return Result()
        if "SELECT user_id FROM public.users" in sql:
            return Result(
                row={"user_id": values["user_id"]}
                if values["user_id"] == ADMIN["user_id"] else None
            )
        if "SELECT social_account_id, platform, external_account_id" in sql:
            rows = [
                account for account in self.accounts.values()
                if account["connected_by"] == values["admin_id"]
                and account["status"] == 1
            ]
            return Result(rows=rows)
        if (
            "SELECT social_account_id, connected_by "
            "FROM public.social_accounts" in sql
        ):
            account = next((
                item for item in self.accounts.values()
                if item["platform"] == "Instagram"
                and item["external_account_id"] == values["account_id"]
            ), None)
            return Result(row=account)
        if "INSERT INTO public.social_accounts" in sql:
            account_id = self.next_account_id
            self.next_account_id += 1
            self.accounts[account_id] = {
                "social_account_id": account_id,
                "platform": "Instagram",
                "external_account_id": values["account_id"],
                "username": values["username"],
                "account_type": values["account_type"],
                "access_token_encrypted": values["token"],
                "token_expires_at": values["expires_at"],
                "granted_scopes": values["scopes"],
                "status": 1,
                "connected_by": values["admin_id"],
            }
            return Result()
        if "UPDATE public.social_accounts SET username" in sql:
            account = self.accounts[values["social_account_id"]]
            account.update({
                "username": values["username"],
                "account_type": values["account_type"],
                "access_token_encrypted": values["token"],
                "token_expires_at": values["expires_at"],
                "granted_scopes": values["scopes"],
                "status": 1,
            })
            return Result()
        if (
            "SELECT social_account_id, external_account_id, "
            "access_token_encrypted" in sql
        ):
            account = self.accounts.get(values["account_id"])
            if (
                account
                and account["connected_by"] == values["admin_id"]
                and account["status"] == 1
            ):
                return Result(row=account)
            return Result()
        if "UPDATE public.social_accounts SET access_token_encrypted" in sql:
            account = self.accounts[values["account_id"]]
            account["access_token_encrypted"] = values["token"]
            account["token_expires_at"] = values["expires_at"]
            return Result()
        if "UPDATE public.social_accounts SET status = 2" in sql:
            account = self.accounts.get(values["account_id"])
            if (
                not account
                or account["connected_by"] != values["admin_id"]
                or account["status"] != 1
            ):
                return Result()
            account["status"] = 2
            account["access_token_encrypted"] = None
            account["token_expires_at"] = None
            return Result(rowcount=1)
        if "SELECT product_id FROM public.products" in sql:
            product_id = values["product_id"]
            return Result(
                row={"product_id": product_id}
                if product_id in self.products else None
            )
        if (
            "SELECT p.product_id, p.product_name" in sql
            and "social_media_posts" in sql
        ):
            post = self.posts.get(values["media_id"])
            return Result(row={
                "product_id": post["product_id"],
                "product_name": self.products[post["product_id"]],
            } if post else None)
        if "SELECT social_post_id FROM public.social_media_posts" in sql:
            post = self.posts.get(values["media_id"])
            return Result(
                row={"social_post_id": post["social_post_id"]}
                if post else None
            )
        if "UPDATE public.social_media_posts SET product_id" in sql:
            self.social_post_update_sql = sql
            post = next(
                item
                for item in self.posts.values()
                if item["social_post_id"] == values["post_id"]
            )
            post.update({
                "product_id": values["product_id"],
                "social_account_id": values["account_id"],
                "post_title": values["title"],
                "post_url": values["url"],
            })
            return Result()
        if "INSERT INTO public.social_media_posts" in sql:
            post_id = self.next_post_id
            self.next_post_id += 1
            self.posts[values["media_id"]] = {
                "social_post_id": post_id,
                "product_id": values["product_id"],
                "social_account_id": values["account_id"],
                "post_title": values["title"],
                "post_url": values["url"],
            }
            return Result(row={"social_post_id": post_id})
        raise AssertionError(f"Unexpected SQL: {sql}")


class IntegrationEngine:
    def __init__(self):
        self.connection = IntegrationConnection()

    def connect(self):
        return self.connection

    def begin(self):
        return self.connection


def setup_function():
    main.app.dependency_overrides.clear()


def teardown_function():
    main.app.dependency_overrides.clear()


def configure_instagram(monkeypatch):
    engine = IntegrationEngine()
    monkeypatch.setattr(instagram, "engine", engine)
    monkeypatch.setattr(
        instagram,
        "instagram_app_id",
        lambda: "instagram-specific-test-app-id",
    )
    monkeypatch.setattr(
        instagram,
        "instagram_app_secret",
        lambda: "instagram-specific-test-app-secret",
    )
    monkeypatch.setattr(
        instagram,
        "instagram_redirect_uri",
        lambda: "https://crm.example.test/integrations/instagram/callback",
    )
    monkeypatch.setattr(instagram, "meta_graph_api_version", lambda: "v25.0")
    monkeypatch.setattr(instagram, "frontend_base_url",
                        lambda: "https://crm.example.test")
    monkeypatch.setattr(
        token_encryption, "instagram_token_encryption_key", lambda: KEY)
    main.app.dependency_overrides[instagram.admin_user] = lambda: ADMIN
    return engine


def response(payload, ok=True):
    class MockResponse:
        def __init__(self):
            self.ok = ok
            self.status_code = 200 if ok else 400

        def json(self):
            return payload

    return MockResponse()


def test_admin_auth_required_for_status_and_connect():
    client = TestClient(main.app)
    assert client.get(
        "/admin/settings/integrations/instagram").status_code == 401
    assert client.get(
        "/admin/settings/integrations/instagram/connect").status_code == 401
    assert client.post(
        "/admin/settings/integrations/instagram/1/subscribe-comments"
    ).status_code == 401


def test_oauth_start_returns_login_url_and_stores_hashed_state(monkeypatch):
    engine = configure_instagram(monkeypatch)
    result = TestClient(main.app).get(
        "/admin/settings/integrations/instagram/connect")

    assert result.status_code == 200
    auth_url = result.json()["authorization_url"]
    query = parse_qs(urlparse(auth_url).query)
    raw_state = query["state"][0]
    assert query["client_id"] == ["instagram-specific-test-app-id"]
    assert query["scope"] == [
        "instagram_business_basic,instagram_business_manage_comments,instagram_business_content_publish"
    ]
    assert raw_state not in engine.connection.states
    assert len(engine.connection.states) == 1


def test_invalid_expired_and_replayed_oauth_state_rejected(monkeypatch):
    engine = configure_instagram(monkeypatch)
    client = TestClient(main.app)
    invalid = client.get(
        "/integrations/instagram/callback?state=invalid&code=x")
    assert invalid.status_code == 400

    expired_state = "expired-state"
    import hashlib
    expired_hash = hashlib.sha256(expired_state.encode()).hexdigest()
    engine.connection.states[expired_hash] = {
        "admin_user_id": ADMIN["user_id"],
        "expires_at": datetime.now(timezone.utc) - timedelta(seconds=1),
    }
    expired = client.get(
        f"/integrations/instagram/callback?state={expired_state}&code=x")
    assert expired.status_code == 400

    start = client.get("/admin/settings/integrations/instagram/connect")
    raw_state = parse_qs(urlparse(start.json()["authorization_url"]).query)[
        "state"][0]
    denial_path = (
        f"/integrations/instagram/callback?state={raw_state}"
        "&error=access_denied"
    )
    denied = client.get(
        denial_path,
        follow_redirects=False,
    )
    replay = client.get(
        f"/integrations/instagram/callback?state={raw_state}&code=replay")
    assert denied.status_code == 303
    assert replay.status_code == 400


def test_oauth_callback_query_is_redacted_before_downstream_logging():
    from backend.instagram_integration import (
        InstagramOAuthCallbackRedactionMiddleware,
    )

    received_scope = {}

    async def capture_scope(scope, _receive, _send):
        received_scope.update(scope)

    middleware = InstagramOAuthCallbackRedactionMiddleware(capture_scope)
    scope = {
        "type": "http",
        "path": "/integrations/instagram/callback",
        "raw_path": (
            b"/integrations/instagram/callback?state=sensitive&code=private"
        ),
        "query_string": b"state=sensitive&code=private",
        "state": {},
    }
    asyncio.run(middleware(scope, None, None))

    assert received_scope["query_string"] == b""
    assert received_scope["raw_path"] == b"/integrations/instagram/callback"
    assert received_scope["state"]["instagram_oauth_callback"] == {
        "state": "sensitive",
        "code": "private",
    }


def test_oauth_exchange_stores_encrypted_token_and_safe_status(monkeypatch):
    engine = configure_instagram(monkeypatch)
    client = TestClient(main.app)
    start = client.get("/admin/settings/integrations/instagram/connect")
    raw_state = parse_qs(urlparse(start.json()["authorization_url"]).query)[
        "state"][0]
    get_payloads = iter([
        {"access_token": "long-lived-secret-token", "expires_in": 5184000},
        {"user_id": "ig-account-100", "username": "dealer_demo",
            "account_type": "Business"},
    ])
    short_response = response({
        "access_token": "short-token",
        "user_id": "ig-account-100",
        "permissions": ["instagram_business_basic"],
    })
    token_exchange_requests = []

    def mock_token_exchange(url, data=None, params=None, timeout=None):
        token_exchange_requests.append({
            "url": url,
            "data": data,
            "params": params,
        })
        return short_response

    monkeypatch.setattr(
        instagram.requests, "post", mock_token_exchange
    )

    def mock_get(url, params=None, timeout=None):
        token_exchange_requests.append({
            "url": url,
            "params": params,
        })
        return response(next(get_payloads))

    monkeypatch.setattr(instagram.requests, "get", mock_get)

    callback_path = (
        f"/integrations/instagram/callback?state={raw_state}"
        "&code=mock-code"
    )
    callback = client.get(callback_path, follow_redirects=False)
    status = client.get("/admin/settings/integrations/instagram")

    assert callback.status_code == 303
    assert "instagram=connected" in callback.headers["location"]
    assert token_exchange_requests[0]["url"] == (
        "https://api.instagram.com/oauth/access_token"
    )
    assert token_exchange_requests[0]["data"]["client_id"] == (
        "instagram-specific-test-app-id"
    )
    assert token_exchange_requests[0]["data"]["client_secret"] == (
        "instagram-specific-test-app-secret"
    )
    assert token_exchange_requests[1]["params"]["client_secret"] == (
        "instagram-specific-test-app-secret"
    )
    assert status.status_code == 200
    body = status.json()
    assert body["connected"] is True
    assert body["accounts"][0]["username"] == "dealer_demo"
    assert "access_token" not in body["accounts"][0]
    stored = next(iter(engine.connection.accounts.values()))
    assert stored["access_token_encrypted"] != "long-lived-secret-token"
    assert token_encryption.decrypt_integration_token(
        stored["access_token_encrypted"]) == "long-lived-secret-token"


def _connected_account(engine):
    encrypted = token_encryption.encrypt_integration_token("safe-test-token")
    engine.connection.accounts[1] = {
        "social_account_id": 1,
        "platform": "Instagram",
        "external_account_id": "ig-account-100",
        "username": "dealer_demo",
        "account_type": "Business",
        "access_token_encrypted": encrypted,
        "token_expires_at": datetime.now(timezone.utc) + timedelta(days=30),
        "granted_scopes": "instagram_business_basic",
        "status": 1,
        "connected_by": ADMIN["user_id"],
    }


def test_subscribe_comments_uses_db_account_and_existing_token(monkeypatch):
    engine = configure_instagram(monkeypatch)
    _connected_account(engine)
    requests_made = []

    def mock_post(url, **kwargs):
        requests_made.append((url, kwargs))
        return response({"success": True})

    monkeypatch.setattr(instagram.requests, "post", mock_post)
    result = TestClient(main.app).post(
        "/admin/settings/integrations/instagram/1/subscribe-comments"
    )

    assert result.status_code == 200
    assert result.json() == {
        "subscribed": True,
        "social_account_id": 1,
        "instagram_account_id": "ig-account-100",
        "subscribed_fields": ["comments"],
    }
    assert len(requests_made) == 1
    url, request_kwargs = requests_made[0]
    assert url == (
        "https://graph.instagram.com/v25.0/"
        "ig-account-100/subscribed_apps"
    )
    assert request_kwargs["data"]["subscribed_fields"] == "comments"
    assert "access_token" in request_kwargs["data"]


def test_subscribe_comments_meta_failure_is_safe(monkeypatch):
    engine = configure_instagram(monkeypatch)
    _connected_account(engine)
    monkeypatch.setattr(
        instagram.requests,
        "post",
        lambda *_args, **_kwargs: response(
            {"error": {"message": "mock Meta failure"}}
        ),
    )

    result = TestClient(main.app).post(
        "/admin/settings/integrations/instagram/1/subscribe-comments"
    )

    assert result.status_code == 502
    assert result.json()["detail"] == (
        "Meta rejected the Instagram comments subscription"
    )
    assert "safe-test-token" not in result.text
    assert "mock Meta failure" not in result.text


def test_subscribe_comments_rejects_missing_connection(monkeypatch):
    configure_instagram(monkeypatch)
    requests_made = []
    monkeypatch.setattr(
        instagram.requests,
        "post",
        lambda *_args, **_kwargs: requests_made.append(True),
    )

    result = TestClient(main.app).post(
        "/admin/settings/integrations/instagram/999/subscribe-comments"
    )

    assert result.status_code == 404
    assert requests_made == []


def test_subscribe_comments_rejects_invalid_token_without_post(monkeypatch):
    engine = configure_instagram(monkeypatch)
    _connected_account(engine)
    requests_made = []

    def fail_token_lookup(_account):
        raise RuntimeError("mock token decryption failure")

    monkeypatch.setattr(instagram, "_valid_token", fail_token_lookup)
    monkeypatch.setattr(
        instagram.requests,
        "post",
        lambda *_args, **_kwargs: requests_made.append(True),
    )

    result = TestClient(main.app).post(
        "/admin/settings/integrations/instagram/1/subscribe-comments"
    )

    assert result.status_code == 409
    assert result.json()["detail"] == (
        "Instagram connection needs to be reauthorized"
    )
    assert requests_made == []


def test_media_retrieval_supports_cursor_pagination(monkeypatch):
    engine = configure_instagram(monkeypatch)
    _connected_account(engine)
    first_page = {
        "data": [{
            "id": "media-1",
            "media_type": "IMAGE",
            "permalink": "https://instagram.test/1",
            "timestamp": "2026-10-01T00:00:00Z",
        }],
        "paging": {"next": "cursor", "cursors": {"after": "cursor-1"}},
    }
    second_page = {
        "data": [{
            "id": "media-2",
            "media_type": "VIDEO",
            "permalink": "https://instagram.test/2",
            "timestamp": "2026-10-02T00:00:00Z",
        }],
        "paging": {"cursors": {}},
    }
    responses = iter([first_page, second_page])
    monkeypatch.setattr(
        instagram.requests,
        "get",
        lambda *_args, **_kwargs: response(next(responses)),
    )
    client = TestClient(main.app)

    first = client.get(
        "/admin/settings/integrations/instagram/media?social_account_id=1")
    second = client.get(
        "/admin/settings/integrations/instagram/media?social_account_id=1"
        "&after=cursor-1"
    )

    assert first.status_code == 200
    assert first.json()["media"][0]["media_id"] == "media-1"
    assert first.json()["next_after"] == "cursor-1"
    assert second.json()["media"][0]["caption"] is None
    assert second.json()["next_after"] is None


def test_media_failure_hides_token_and_rejects_invalid_product(monkeypatch):
    engine = configure_instagram(monkeypatch)
    _connected_account(engine)
    denied_response = response({"error": {"message": "denied"}}, ok=False)
    monkeypatch.setattr(
        instagram.requests, "get", lambda *_args, **_kwargs: denied_response
    )
    client = TestClient(main.app)

    media_failure = client.get(
        "/admin/settings/integrations/instagram/media?social_account_id=1")
    invalid_product = client.post(
        "/admin/settings/integrations/instagram/media/media-1/map",
        json={"social_account_id": 1, "product_id": 999},
    )

    assert media_failure.status_code == 502
    assert "safe-test-token" not in media_failure.text
    assert invalid_product.status_code == 422


def test_media_maps_to_product_and_disconnect_keeps_mapping(monkeypatch):
    engine = configure_instagram(monkeypatch)
    _connected_account(engine)
    meta_responses = iter([
        response({"data": [{
            "id": "media-9",
            "media_type": "IMAGE",
            "permalink": "https://instagram.test/9",
            "timestamp": "2026-10-03T00:00:00Z",
        }]}),
        response({
            "id": "media-9",
            "media_type": "IMAGE",
            "permalink": "https://instagram.test/9",
            "timestamp": "2026-10-03T00:00:00Z",
            "caption": "Fortuner listing",
        }),
        response({
            "data": [{
                "id": "media-9",
                "media_type": "IMAGE",
                "permalink": "https://instagram.test/9",
                "timestamp": "2026-10-03T00:00:00Z",
            }],
        }),
        response({
            "id": "media-9",
            "media_type": "IMAGE",
            "permalink": "https://instagram.test/9",
            "timestamp": "2026-10-03T00:00:00Z",
            "caption": "Fortuner listing",
        }),
    ])
    monkeypatch.setattr(
        instagram.requests, "get", lambda *_args, **_kwargs: next(
            meta_responses)
    )
    client = TestClient(main.app)

    mapped = client.post(
        "/admin/settings/integrations/instagram/media/media-9/map",
        json={"social_account_id": 1, "product_id": 10},
    )
    remapped = client.post(
        "/admin/settings/integrations/instagram/media/media-9/map",
        json={"social_account_id": 1, "product_id": 10},
    )
    disconnected = client.post(
        "/admin/settings/integrations/instagram/1/disconnect")

    assert mapped.status_code == 200
    assert remapped.status_code == 200
    assert mapped.json()["product_id"] == 10
    assert (
        "updated_at = timezone('UTC', CURRENT_TIMESTAMP)"
        in engine.connection.social_post_update_sql
    )
    assert engine.connection.posts["media-9"]["social_account_id"] == 1
    assert disconnected.status_code == 200
    assert engine.connection.posts["media-9"]["product_id"] == 10
    assert engine.connection.accounts[1]["access_token_encrypted"] is None


def test_token_exchange_failure_consumes_state_without_creating_account(
    monkeypatch,
):
    engine = configure_instagram(monkeypatch)
    client = TestClient(main.app)
    start = client.get("/admin/settings/integrations/instagram/connect")
    state_query = parse_qs(urlparse(start.json()["authorization_url"]).query)
    state = state_query["state"][0]

    def fail_token_exchange(*_args, **_kwargs):
        raise instagram.requests.RequestException("mock exchange failure")

    monkeypatch.setattr(
        instagram.requests, "post", fail_token_exchange
    )
    callback = client.get(
        f"/integrations/instagram/callback?state={state}&code=mock",
        follow_redirects=False,
    )
    replay = client.get(
        f"/integrations/instagram/callback?state={state}&code=mock",
        follow_redirects=False,
    )

    assert callback.status_code == 303
    assert "instagram=failed" in callback.headers["location"]
    assert engine.connection.accounts == {}
    assert replay.status_code == 400


def test_migration_adds_nullable_post_provenance(monkeypatch):
    migration = import_module(
        "backend.alembic.versions.20261003_13_add_instagram_connections"
    )
    calls = []

    class Operations:
        def __getattr__(self, name):
            def record(*args, **kwargs):
                calls.append((name, args, kwargs))
            return record

    monkeypatch.setattr(migration, "op", Operations())
    migration.upgrade()
    add_column = next(call for call in calls if call[0] == "add_column")
    assert add_column[1][0] == "social_media_posts"
    account_column = add_column[1][1]
    assert account_column.name == "social_account_id"
    assert account_column.nullable is True
    assert not any("vehicles" in repr(call).lower() for call in calls)
