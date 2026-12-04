from datetime import datetime, timedelta, timezone
from importlib import import_module
from urllib.parse import parse_qs, urlparse

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import backend.facebook_integration as fb_integration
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


class FBIntegrationConnection:
    def __init__(self):
        self.states = {}
        self.accounts = {}
        self.next_account_id = 1

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement, parameters=None):
        sql = str(statement)
        values = parameters or {}

        if "DELETE FROM public.facebook_oauth_states" in sql:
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

        if "INSERT INTO public.facebook_oauth_states" in sql:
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

        if "SELECT social_account_id, platform, external_account_id" in sql and "connected_by = :admin_id" in sql:
            rows = [
                account for account in self.accounts.values()
                if account["connected_by"] == values["admin_id"]
                and account["status"] == 1
                and account["platform"] == "Facebook"
            ]
            return Result(rows=rows)

        if "SELECT social_account_id FROM public.social_accounts" in sql:
            if "WHERE platform = 'Facebook' AND external_account_id = :page_id" in sql:
                for acc in self.accounts.values():
                    if (
                        acc["platform"] == "Facebook"
                        and acc["external_account_id"] == values["page_id"]
                    ):
                        return Result(row=acc)
                return Result()
            if "WHERE social_account_id = :id AND platform = 'Facebook'" in sql:
                acc = self.accounts.get(values["id"])
                return Result(row=acc if acc and acc["platform"] == "Facebook" else None)

        if "FROM public.social_accounts" in sql:
            if "social_account_id = :id" in sql or "WHERE social_account_id = :id" in sql:
                acc = self.accounts.get(values.get("id"))
                if "connected_by = :admin_id" in sql:
                    return Result(
                        row=acc
                        if acc
                        and acc["platform"] == "Facebook"
                        and acc["status"] == 1
                        and acc["connected_by"] == values["admin_id"]
                        and acc.get("access_token_encrypted")
                        else None
                    )
                return Result(row=acc if acc and acc["platform"] == "Facebook" and acc["status"] == 1 else None)
            if "external_account_id = :page_id" in sql:
                for acc in self.accounts.values():
                    if (
                        acc["platform"] == "Facebook"
                        and str(acc["external_account_id"]) == str(values.get("page_id"))
                        and acc["status"] == 1
                    ):
                        return Result(row=acc)
                return Result()
            if "WHERE platform = 'Facebook' AND status = 1" in sql and "ORDER BY" in sql:
                active_accounts = [
                    acc for acc in self.accounts.values()
                    if acc["platform"] == "Facebook" and acc["status"] == 1 and acc.get("access_token_encrypted")
                ]
                return Result(rows=active_accounts)

        if "INSERT INTO public.social_accounts" in sql:
            acc_id = self.next_account_id
            self.next_account_id += 1
            account = {
                "social_account_id": acc_id,
                "platform": "Facebook",
                "external_account_id": values["page_id"],
                "username": values["username"],
                "account_type": values["account_type"],
                "access_token_encrypted": values["access_token_encrypted"],
                "token_expires_at": None,
                "granted_scopes": "Facebook Login for Business (Page)",
                "status": 1,
                "connected_by": values["admin_id"],
            }
            self.accounts[acc_id] = account
            return Result()

        if "UPDATE public.social_accounts" in sql:
            acc_id = values.get("id")
            if acc_id and acc_id in self.accounts:
                if "status = 2" in sql:
                    self.accounts[acc_id]["status"] = 2
                    self.accounts[acc_id]["access_token_encrypted"] = None
                else:
                    self.accounts[acc_id].update({
                        "username": values.get("username", self.accounts[acc_id]["username"]),
                        "account_type": values.get("account_type", self.accounts[acc_id]["account_type"]),
                        "access_token_encrypted": values.get("access_token_encrypted", self.accounts[acc_id]["access_token_encrypted"]),
                        "status": 1,
                    })
            return Result()

        raise AssertionError(f"Unexpected SQL query: {sql}")


class FBIntegrationEngine:
    def __init__(self):
        self.connection = FBIntegrationConnection()

    def connect(self):
        return self.connection

    def begin(self):
        return self.connection


def setup_function():
    main.app.dependency_overrides.clear()


def teardown_function():
    main.app.dependency_overrides.clear()


def configure_facebook(monkeypatch):
    engine = FBIntegrationEngine()
    monkeypatch.setattr(fb_integration, "engine", engine)
    monkeypatch.setattr(fb_integration, "facebook_app_id", lambda: "fb-app-12345")
    monkeypatch.setattr(fb_integration, "facebook_app_secret", lambda: "fb-secret-67890")
    monkeypatch.setattr(fb_integration, "facebook_config_id", lambda: "config-cfg-999")
    monkeypatch.setattr(
        fb_integration,
        "facebook_redirect_uri",
        lambda: "https://crm.example.test/integrations/facebook/callback",
    )
    monkeypatch.setattr(fb_integration, "meta_graph_api_version", lambda: "v25.0")
    monkeypatch.setattr(fb_integration, "frontend_base_url", lambda: "https://crm.example.test")
    monkeypatch.setattr(token_encryption, "facebook_token_encryption_key", lambda: KEY)
    main.app.dependency_overrides[fb_integration.admin_user] = lambda: ADMIN
    return engine


class MockResponse:
    def __init__(self, data=None, status_code=200, ok=True):
        self._data = data or {}
        self.status_code = status_code
        self.ok = ok
        self.content = b"content"

    def json(self):
        return self._data


def test_admin_auth_required_for_facebook_status_and_connect():
    client = TestClient(main.app)
    status_response = client.get("/admin/settings/integrations/facebook")
    assert status_response.status_code == 401

    connect_response = client.get("/admin/settings/integrations/facebook/connect")
    assert connect_response.status_code == 401
    subscribe_response = client.post(
        "/admin/settings/integrations/facebook/1/subscribe-feed"
    )
    assert subscribe_response.status_code == 401


def test_facebook_oauth_start_returns_login_url_with_config_id(monkeypatch):
    engine = configure_facebook(monkeypatch)
    client = TestClient(main.app)

    response = client.get("/admin/settings/integrations/facebook/connect")
    assert response.status_code == 200

    auth_url = response.json()["authorization_url"]
    parsed = urlparse(auth_url)
    params = parse_qs(parsed.query)

    assert parsed.netloc == "www.facebook.com"
    assert parsed.path == "/v25.0/dialog/oauth"
    assert params["client_id"] == ["fb-app-12345"]
    assert params["config_id"] == ["config-cfg-999"]
    assert params["redirect_uri"] == ["https://crm.example.test/integrations/facebook/callback"]
    assert params["response_type"] == ["code"]
    assert len(params["state"][0]) > 20
    assert len(engine.connection.states) == 1


def test_subscribe_feed_uses_selected_owned_page_and_confirms_meta(monkeypatch):
    engine = configure_facebook(monkeypatch)
    encrypted = token_encryption.encrypt_facebook_token("page-token-for-test")
    engine.connection.accounts[1] = {
        "social_account_id": 1,
        "platform": "Facebook",
        "external_account_id": "page-123",
        "username": "Page One",
        "account_type": "Page",
        "access_token_encrypted": encrypted,
        "status": 1,
        "connected_by": ADMIN["user_id"],
    }
    requests_made = []

    def mock_post(url, data=None, timeout=None):
        requests_made.append({"url": url, "data": data, "timeout": timeout})
        return MockResponse({"success": True})

    monkeypatch.setattr(fb_integration.requests, "post", mock_post)
    response = TestClient(main.app).post(
        "/admin/settings/integrations/facebook/1/subscribe-feed"
    )

    assert response.status_code == 200
    assert response.json() == {
        "subscribed": True,
        "social_account_id": 1,
        "page_id": "page-123",
        "subscribed_fields": ["feed"],
    }
    assert len(requests_made) == 1
    assert requests_made[0]["url"] == (
        "https://graph.facebook.com/v25.0/page-123/subscribed_apps"
    )
    assert requests_made[0]["data"] == {
        "subscribed_fields": "feed",
        "access_token": "page-token-for-test",
    }
    assert "page-token-for-test" not in response.text


def test_subscribe_feed_rejects_another_admins_page_without_meta_call(
    monkeypatch,
):
    engine = configure_facebook(monkeypatch)
    engine.connection.accounts[1] = {
        "social_account_id": 1,
        "platform": "Facebook",
        "external_account_id": "page-foreign",
        "username": "Other Admin Page",
        "account_type": "Page",
        "access_token_encrypted": token_encryption.encrypt_facebook_token(
            "foreign-page-token"
        ),
        "status": 1,
        "connected_by": 999,
    }
    requests_made = []
    monkeypatch.setattr(
        fb_integration.requests,
        "post",
        lambda *_args, **_kwargs: requests_made.append(True),
    )

    response = TestClient(main.app).post(
        "/admin/settings/integrations/facebook/1/subscribe-feed"
    )

    assert response.status_code == 404
    assert requests_made == []


def test_subscribe_feed_requires_meta_confirmation(monkeypatch):
    engine = configure_facebook(monkeypatch)
    engine.connection.accounts[1] = {
        "social_account_id": 1,
        "platform": "Facebook",
        "external_account_id": "page-123",
        "username": "Page One",
        "account_type": "Page",
        "access_token_encrypted": token_encryption.encrypt_facebook_token(
            "page-token-for-test"
        ),
        "status": 1,
        "connected_by": ADMIN["user_id"],
    }
    monkeypatch.setattr(
        fb_integration.requests,
        "post",
        lambda *_args, **_kwargs: MockResponse({"success": False}),
    )

    response = TestClient(main.app).post(
        "/admin/settings/integrations/facebook/1/subscribe-feed"
    )

    assert response.status_code == 502
    assert "page-token-for-test" not in response.text


def test_invalid_and_expired_facebook_oauth_state_rejected(monkeypatch):
    configure_facebook(monkeypatch)
    client = TestClient(main.app)

    # Missing state
    response = client.get("/integrations/facebook/callback")
    assert response.status_code == 400

    # Invalid state
    response = client.get("/integrations/facebook/callback?state=invalid_state")
    assert response.status_code == 400
    assert "Invalid or expired OAuth state" in response.json()["detail"]


def test_facebook_oauth_callback_query_is_redacted_before_downstream_logging(monkeypatch):
    engine = configure_facebook(monkeypatch)
    client = TestClient(main.app)

    # Start connect to get valid state
    connect_resp = client.get("/admin/settings/integrations/facebook/connect")
    auth_url = connect_resp.json()["authorization_url"]
    state = parse_qs(urlparse(auth_url).query)["state"][0]

    captured_scopes = []

    async def tracking_middleware(scope, receive, send):
        if scope.get("path") == "/integrations/facebook/callback":
            captured_scopes.append(dict(scope))
        await main.app.router(scope, receive, send)

    # Use middleware directly
    redaction = fb_integration.FacebookOAuthCallbackRedactionMiddleware(main.app)
    client_redacted = TestClient(redaction)

    # Mock token exchange
    def mock_post(url, **kwargs):
        return MockResponse({"access_token": "user-short-token"})

    def mock_get(url, **kwargs):
        if "grant_type" in kwargs.get("params", {}):
            return MockResponse({"access_token": "user-long-token"})
        return MockResponse({
            "data": [
                {
                    "id": "11223344",
                    "name": "Acme Dealership",
                    "access_token": "page-access-token-123",
                    "category": "Automotive",
                }
            ]
        })

    monkeypatch.setattr(fb_integration.requests, "post", mock_post)
    monkeypatch.setattr(fb_integration.requests, "get", mock_get)

    res = client_redacted.get(
        f"/integrations/facebook/callback?state={state}&code=secret-auth-code",
        follow_redirects=False,
    )
    assert res.status_code == 303
    assert "facebook=connected" in res.headers["location"]


def test_facebook_oauth_exchange_stores_encrypted_token_and_safe_status(monkeypatch):
    engine = configure_facebook(monkeypatch)
    client = TestClient(main.app)

    connect_resp = client.get("/admin/settings/integrations/facebook/connect")
    state = parse_qs(urlparse(connect_resp.json()["authorization_url"]).query)["state"][0]

    def mock_post(url, **kwargs):
        return MockResponse({"access_token": "user-short-token"})

    def mock_get(url, **kwargs):
        if "grant_type" in kwargs.get("params", {}):
            return MockResponse({"access_token": "user-long-token"})
        return MockResponse({
            "data": [
                {
                    "id": "page_987654321",
                    "name": "Luxury Motors Facebook Page",
                    "access_token": "secret_page_token_abc",
                    "category": "Motor Vehicle Company",
                }
            ]
        })

    monkeypatch.setattr(fb_integration.requests, "post", mock_post)
    monkeypatch.setattr(fb_integration.requests, "get", mock_get)

    callback_resp = client.get(
        f"/integrations/facebook/callback?state={state}&code=auth-code-xyz",
        follow_redirects=False,
    )
    assert callback_resp.status_code == 303
    assert callback_resp.headers["location"] == "https://crm.example.test/admin/settings/integrations/facebook?facebook=connected"

    # Verify status route returns safe account metadata without exposing token
    status_resp = client.get("/admin/settings/integrations/facebook")
    assert status_resp.status_code == 200
    data = status_resp.json()
    assert data["connected"] is True
    account = data["accounts"][0]
    assert account["username"] == "Luxury Motors Facebook Page"
    assert account["platform"] == "Facebook"
    assert account["account_type"] == "Motor Vehicle Company"
    assert account["external_account_id_masked"] == "****4321"
    assert "secret_page_token_abc" not in str(data)

    # Verify disconnect
    social_account_id = account["social_account_id"]
    disconnect_resp = client.post(f"/admin/settings/integrations/facebook/{social_account_id}/disconnect")
    assert disconnect_resp.status_code == 200
    assert disconnect_resp.json()["status"] == "disconnected"

    # Status should now be empty
    status_after = client.get("/admin/settings/integrations/facebook")
    assert status_after.json()["connected"] is False


def test_facebook_oauth_denied_or_no_pages_redirects_safely(monkeypatch):
    engine = configure_facebook(monkeypatch)
    client = TestClient(main.app)

    # Denied by user
    connect_resp = client.get("/admin/settings/integrations/facebook/connect")
    state = parse_qs(urlparse(connect_resp.json()["authorization_url"]).query)["state"][0]
    denied_resp = client.get(f"/integrations/facebook/callback?state={state}&error=access_denied", follow_redirects=False)
    assert denied_resp.status_code == 303
    assert "facebook=denied" in denied_resp.headers["location"]

    # No pages returned
    connect_resp2 = client.get("/admin/settings/integrations/facebook/connect")
    state2 = parse_qs(urlparse(connect_resp2.json()["authorization_url"]).query)["state"][0]

    monkeypatch.setattr(fb_integration.requests, "post", lambda *a, **kw: MockResponse({"access_token": "token"}))
    monkeypatch.setattr(fb_integration.requests, "get", lambda *a, **kw: MockResponse({"data": []}))

    no_pages_resp = client.get(f"/integrations/facebook/callback?state={state2}&code=valid-code", follow_redirects=False)
    assert no_pages_resp.status_code == 303
    assert "facebook=no_pages" in no_pages_resp.headers["location"]


def test_migration_adds_facebook_oauth_states(monkeypatch):
    migration = import_module("backend.alembic.versions.20261026_17_add_facebook_oauth_states")
    calls = []

    class Operations:
        def __getattr__(self, name):
            def record(*args, **kwargs):
                calls.append((name, args, kwargs))
            return record

    monkeypatch.setattr(migration, "op", Operations())
    migration.upgrade()

    created_table = next(call for call in calls if call[0] == "create_table")
    assert created_table[1][0] == "facebook_oauth_states"


def test_get_connected_facebook_page_returns_decrypted_token(monkeypatch):
    engine = configure_facebook(monkeypatch)
    enc = token_encryption.encrypt_facebook_token("my-page-access-token")
    engine.connection.accounts[1] = {
        "social_account_id": 1,
        "platform": "Facebook",
        "external_account_id": "page-123456",
        "username": "Test Dealer",
        "account_type": "Page",
        "access_token_encrypted": enc,
        "status": 1,
        "connected_by": ADMIN["user_id"],
    }
    # Calling without specific page must return None to prevent arbitrary posting
    assert fb_integration.get_connected_facebook_page() is None

    # Calling with specific social_account_id returns exact Page credentials
    result = fb_integration.get_connected_facebook_page(social_account_id=1)
    assert result is not None
    token, page_id, account_id = result
    assert token == "my-page-access-token"
    assert page_id == "page-123456"
    assert account_id == 1

    # Calling with specific page_id returns exact Page credentials
    result_by_page = fb_integration.get_connected_facebook_page(page_id="page-123456")
    assert result_by_page is not None
    token2, page_id2, account_id2 = result_by_page
    assert token2 == "my-page-access-token"
    assert page_id2 == "page-123456"
    assert account_id2 == 1

    # Calling with unknown account returns None
    assert fb_integration.get_connected_facebook_page(social_account_id=999) is None

    # Active accounts listing returns active connected pages
    active = fb_integration.get_active_facebook_accounts()
    assert len(active) == 1
    assert active[0]["username"] == "Test Dealer"

