import pytest
from fastapi.testclient import TestClient

from backend.config import cors_origins
import backend.main as main


FLUTTER_WEB_ORIGINS = (
    "http://localhost:54568",
    "http://localhost:62153",
    "http://127.0.0.1:62153",
    "http://localhost:52222",
)
LAN_FRONTEND_ORIGIN = "http://192.168.7.79:3000"


def test_lan_frontend_preflight_allows_login_with_credentials_and_required_headers():
    response = TestClient(main.app).options(
        "/auth/login",
        headers={
            "Origin": LAN_FRONTEND_ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == LAN_FRONTEND_ORIGIN
    assert response.headers["access-control-allow-credentials"] == "true"
    assert "POST" in response.headers["access-control-allow-methods"]
    allowed_headers = response.headers["access-control-allow-headers"].lower()
    assert "authorization" in allowed_headers
    assert "content-type" in allowed_headers


def test_lan_origin_is_added_without_dropping_configured_origins(monkeypatch):
    monkeypatch.setenv(
        "BACKEND_CORS_ORIGINS",
        "http://localhost:3000,http://localhost:3001",
    )

    assert cors_origins() == [
        "http://localhost:3000",
        "http://localhost:3001",
        LAN_FRONTEND_ORIGIN,
    ]


@pytest.mark.parametrize("origin", FLUTTER_WEB_ORIGINS)
def test_flutter_web_preflight_allows_login_and_api_requests(origin):
    client = TestClient(main.app)

    for path, method in (("/auth/login", "POST"), ("/admin/me", "GET")):
        response = client.options(
            path,
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": method,
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )

        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == origin
        assert response.headers["access-control-allow-credentials"] == "true"
        allowed_methods = response.headers["access-control-allow-methods"]
        assert method in allowed_methods
        allowed_headers = response.headers["access-control-allow-headers"]
        assert "authorization" in allowed_headers.lower()
        assert "content-type" in allowed_headers.lower()


def test_flutter_web_origin_can_send_login_and_read_error_response(monkeypatch):
    origin = FLUTTER_WEB_ORIGINS[0]
    monkeypatch.setattr(main, "authenticate_user", lambda *_args: None)

    response = TestClient(main.app).post(
        "/auth/login",
        headers={"Origin": origin},
        json={"email": "user@example.com", "password": "invalid"},
    )

    assert response.status_code == 401
    assert response.headers["access-control-allow-origin"] == origin
    assert response.headers["access-control-allow-credentials"] == "true"


def test_flutter_web_origin_can_read_successful_login_response(monkeypatch):
    origin = FLUTTER_WEB_ORIGINS[0]
    user = {
        "user_id": 10,
        "first_name": "Ada",
        "last_name": "Admin",
        "email": "ada@example.com",
        "phone": None,
        "password": "unused",
        "user_type_id": 1,
        "status": 1,
    }
    monkeypatch.setattr(main, "authenticate_user", lambda *_args: user)
    monkeypatch.setattr(main, "create_access_token", lambda _user: "test-token")

    response = TestClient(main.app).post(
        "/auth/login",
        headers={"Origin": origin},
        json={"email": user["email"], "password": "unused"},
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert response.headers["access-control-allow-credentials"] == "true"
    assert response.json()["access_token"] == "test-token"


def test_unlisted_origin_is_not_allowed():
    client = TestClient(main.app)

    for origin in (
        "http://example.invalid:62153",
        "http://localhost.example.invalid:54568",
        "https://localhost:54568",
    ):
        response = client.options(
            "/auth/login",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
            },
        )

        assert response.status_code == 400
        assert "access-control-allow-origin" not in response.headers


def test_existing_configured_origins_remain_allowed():
    client = TestClient(main.app)

    for origin in cors_origins():
        response = client.options(
            "/auth/login",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
            },
        )

        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == origin
