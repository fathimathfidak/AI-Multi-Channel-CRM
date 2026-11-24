from datetime import datetime, timezone

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import pytest

import backend.auth as auth
import backend.main as main
import backend.whatsapp_connections as connections
from backend.token_encryption import decrypt_whatsapp_token


ADMIN = {
    "user_id": 5,
    "first_name": "Admin",
    "last_name": "User",
    "email": "admin@example.com",
    "phone": None,
    "user_type_id": 1,
    "status": 1,
}
STAFF = {
    **ADMIN,
    "user_id": 8,
    "user_type_id": 3,
}
ENCRYPTION_KEY = Fernet.generate_key().decode("ascii")
ACCESS_TOKEN = "synthetic-whatsapp-access-token"


class Result:
    def __init__(self, *, rows=None, row=None):
        self.rows = rows or []
        self.row = row

    def mappings(self):
        return self

    def all(self):
        return self.rows

    def first(self):
        return self.row

    def one(self):
        if self.row is None:
            raise AssertionError("Expected one returned connection")
        return self.row


class MemoryConnection:
    def __init__(self):
        self.records = {}
        self.next_id = 1

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement, params=None):
        query = str(statement)
        values = params or {}

        if (
            "FROM public.whatsapp_connections" in query
            and "WHERE phone_number_id" in query
        ):
            row = next(
                (
                    {"connection_id": record["connection_id"]}
                    for record in self.records.values()
                    if record["phone_number_id"] == values["phone_number_id"]
                ),
                None,
            )
            return Result(row=row)

        if (
            "FROM public.whatsapp_connections" in query
            and "WHERE connection_id" in query
        ):
            record = self.records.get(values["connection_id"])
            return Result(row=self._public_row(record) if record else None)

        if (
            "FROM public.whatsapp_connections" in query
            and "ORDER BY connection_id" in query
        ):
            return Result(
                rows=[
                    self._public_row(record)
                    for record in self.records.values()
                ]
            )

        if "INSERT INTO public.whatsapp_connections" in query:
            record = {
                "connection_id": self.next_id,
                "display_phone_number": values["display_phone_number"],
                "phone_number_id": values["phone_number_id"],
                "whatsapp_business_account_id":
                    values["whatsapp_business_account_id"],
                "connection_type": values.get("connection_type", "legacy"),
                "coexistence_enabled": values.get(
                    "coexistence_enabled",
                    False,
                ),
                "access_token_encrypted": values["access_token_encrypted"],
                "status": values["status"],
                "created_at": datetime.now(timezone.utc),
                "updated_at": datetime.now(timezone.utc),
            }
            self.records[self.next_id] = record
            self.next_id += 1
            return Result(row=self._public_row(record))

        if query.lstrip().startswith("UPDATE public."):
            return Result()

        raise AssertionError(f"Unexpected SQL query: {query}")

    @staticmethod
    def _public_row(record):
        if record is None:
            return None
        return {
            key: value
            for key, value in record.items()
            if key != "access_token_encrypted"
        }


class MemoryEngine:
    def __init__(self):
        self.connection = MemoryConnection()

    def connect(self):
        return self.connection

    def begin(self):
        return self.connection


def setup_function():
    main.app.dependency_overrides.clear()


def teardown_function():
    main.app.dependency_overrides.clear()


def configure_admin(monkeypatch, engine=None):
    if engine is not None:
        monkeypatch.setattr(connections, "engine", engine)
    main.app.dependency_overrides[connections.admin_user] = lambda: ADMIN


def register_test_connection():
    return connections.register_connection(
        display_phone_number="+1 (415) 555-2671",
        phone_number_id="123456789",
        whatsapp_business_account_id="987654321",
        access_token=ACCESS_TOKEN,
        connection_status="active",
    )


def test_register_connection_encrypts_token_and_returns_safe_metadata(
    monkeypatch,
):
    memory_engine = MemoryEngine()
    monkeypatch.setattr(connections, "engine", memory_engine)
    monkeypatch.setenv("WHATSAPP_TOKEN_ENCRYPTION_KEY", ENCRYPTION_KEY)

    result = register_test_connection()
    stored = memory_engine.connection.records[1]

    assert result["display_phone_number"] == "+14155552671"
    assert result["status"] == "active"
    assert "access_token" not in result
    assert "access_token_encrypted" not in result
    assert ACCESS_TOKEN not in str(result)
    assert stored["access_token_encrypted"] != ACCESS_TOKEN
    assert decrypt_whatsapp_token(stored["access_token_encrypted"]) == (
        ACCESS_TOKEN
    )


def test_duplicate_phone_number_id_is_rejected(monkeypatch):
    monkeypatch.setattr(connections, "engine", MemoryEngine())
    monkeypatch.setenv("WHATSAPP_TOKEN_ENCRYPTION_KEY", ENCRYPTION_KEY)
    register_test_connection()

    with pytest.raises(connections.WhatsAppConnectionConflict):
        register_test_connection()


def test_unknown_connection_returns_not_found(monkeypatch):
    configure_admin(monkeypatch, MemoryEngine())

    response = TestClient(main.app).get(
        "/admin/settings/integrations/whatsapp/connections/999"
    )

    assert response.status_code == 404


def test_connection_status_endpoints_require_admin(monkeypatch):
    monkeypatch.setattr(connections, "engine", MemoryEngine())
    client = TestClient(main.app)

    assert client.get(
        "/admin/settings/integrations/whatsapp/connections"
    ).status_code == 401

    main.app.dependency_overrides[auth.current_user] = lambda: STAFF
    assert client.get(
        "/admin/settings/integrations/whatsapp/connections"
    ).status_code == 403


def test_legacy_environment_connection_is_listed_without_token(
    monkeypatch,
):
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123456789")
    monkeypatch.setenv("WHATSAPP_BUSINESS_ACCOUNT_ID", "987654321")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", ACCESS_TOKEN)
    configure_admin(monkeypatch, MemoryEngine())

    response = TestClient(main.app).get(
        "/admin/settings/integrations/whatsapp/connections"
    )

    assert response.status_code == 200
    payload = response.json()
    assert len(payload["connections"]) == 1
    connection = payload["connections"][0]
    assert connection["source"] == "environment"
    assert connection["status"] == "legacy_configured"
    assert connection["phone_number_id"] == "123456789"
    assert "access_token" not in connection
    assert "access_token_encrypted" not in connection
    assert ACCESS_TOKEN not in response.text


def test_admin_can_import_legacy_connection_without_exposing_token(
    monkeypatch,
):
    memory_engine = MemoryEngine()
    monkeypatch.setattr(connections, "engine", memory_engine)
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123456789")
    monkeypatch.setenv("WHATSAPP_BUSINESS_ACCOUNT_ID", "987654321")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", ACCESS_TOKEN)
    monkeypatch.setenv("WHATSAPP_TOKEN_ENCRYPTION_KEY", ENCRYPTION_KEY)
    main.app.dependency_overrides[connections.admin_user] = lambda: ADMIN

    response = TestClient(main.app).post(
        "/admin/settings/integrations/whatsapp/connections/import-legacy",
        json={"display_phone_number": "+1 415 555 2671"},
    )

    assert response.status_code == 201
    assert response.json()["connection"]["status"] == "active"
    assert ACCESS_TOKEN not in response.text
    assert "access_token_encrypted" not in response.text
    stored = memory_engine.connection.records[1]
    assert decrypt_whatsapp_token(stored["access_token_encrypted"]) == (
        ACCESS_TOKEN
    )


def test_import_fails_closed_without_encryption_key(monkeypatch):
    memory_engine = MemoryEngine()
    monkeypatch.setattr(connections, "engine", memory_engine)
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123456789")
    monkeypatch.setenv("WHATSAPP_BUSINESS_ACCOUNT_ID", "987654321")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", ACCESS_TOKEN)
    monkeypatch.delenv("WHATSAPP_TOKEN_ENCRYPTION_KEY", raising=False)
    main.app.dependency_overrides[connections.admin_user] = lambda: ADMIN

    response = TestClient(main.app).post(
        "/admin/settings/integrations/whatsapp/connections/import-legacy",
        json={"display_phone_number": "+1 415 555 2671"},
    )

    assert response.status_code == 503
    assert memory_engine.connection.records == {}
    assert ACCESS_TOKEN not in response.text


def test_dashboard_registration_reuses_and_encrypts_existing_token(
    monkeypatch,
):
    memory_engine = MemoryEngine()
    monkeypatch.setattr(connections, "engine", memory_engine)
    monkeypatch.setattr(
        connections,
        "_verify_dashboard_connection",
        lambda **_kwargs: None,
    )
    monkeypatch.setattr(
        connections,
        "whatsapp_embedded_signup_enabled",
        lambda: True,
    )
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "888888888")
    monkeypatch.setenv("WHATSAPP_BUSINESS_ACCOUNT_ID", "987654321")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", ACCESS_TOKEN)
    monkeypatch.setenv("WHATSAPP_TOKEN_ENCRYPTION_KEY", ENCRYPTION_KEY)
    main.app.dependency_overrides[connections.admin_user] = lambda: ADMIN

    response = TestClient(main.app).post(
        "/admin/settings/integrations/whatsapp/connections/register-dashboard",
        json={
            "display_phone_number": "+91 9995715997",
            "phone_number_id": "123456789",
            "whatsapp_business_account_id": "987654321",
        },
    )

    assert response.status_code == 201
    result = response.json()["connection"]
    assert result["phone_number_id"] == "123456789"
    assert result["connection_type"] == "coexistence"
    assert result["coexistence_enabled"] is True
    assert result["status"] == "active"
    assert "access_token" not in response.text
    assert "access_token_encrypted" not in response.text
    assert ACCESS_TOKEN not in response.text
    stored = memory_engine.connection.records[1]
    assert decrypt_whatsapp_token(stored["access_token_encrypted"]) == (
        ACCESS_TOKEN
    )
    assert connections._legacy_configuration()[0] == "888888888"


def test_dashboard_registration_requires_admin(monkeypatch):
    main.app.dependency_overrides[auth.current_user] = lambda: STAFF

    response = TestClient(main.app).post(
        "/admin/settings/integrations/whatsapp/connections/register-dashboard",
        json={
            "display_phone_number": "+91 9995715997",
            "phone_number_id": "123456789",
            "whatsapp_business_account_id": "987654321",
        },
    )

    assert response.status_code == 403


def test_dashboard_registration_refuses_if_existing_token_cannot_verify(
    monkeypatch,
):
    memory_engine = MemoryEngine()
    monkeypatch.setattr(connections, "engine", memory_engine)
    monkeypatch.setattr(
        connections,
        "whatsapp_embedded_signup_enabled",
        lambda: True,
    )

    def reject_verification(**_kwargs):
        raise connections.MetaConnectionVerificationFailed

    monkeypatch.setattr(
        connections,
        "_verify_dashboard_connection",
        reject_verification,
    )
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "888888888")
    monkeypatch.setenv("WHATSAPP_BUSINESS_ACCOUNT_ID", "987654321")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", ACCESS_TOKEN)
    main.app.dependency_overrides[connections.admin_user] = lambda: ADMIN

    response = TestClient(main.app).post(
        "/admin/settings/integrations/whatsapp/connections/register-dashboard",
        json={
            "display_phone_number": "+91 9995715997",
            "phone_number_id": "123456789",
            "whatsapp_business_account_id": "987654321",
        },
    )

    assert response.status_code == 502
    assert memory_engine.connection.records == {}
    assert ACCESS_TOKEN not in response.text


def test_dashboard_number_verification_checks_coexistence_and_account(
    monkeypatch,
):
    class Response:
        ok = True

        def __init__(self, value):
            self.value = value

        def json(self):
            return self.value

    responses = iter([
        Response({
            "id": "123456789",
            "display_phone_number": "+91 99957 15997",
            "is_on_biz_app": True,
            "platform_type": "CLOUD_API",
        }),
        Response({"data": [{"id": "123456789"}]}),
        Response({
            "data": [{
                "whatsapp_business_api_data": {"id": "crm-app-id"},
            }],
        }),
    ])
    calls = []

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return next(responses)

    monkeypatch.setattr(connections.requests, "get", fake_get)
    monkeypatch.setattr(
        connections,
        "whatsapp_graph_api_version",
        lambda: "v27.0",
    )
    monkeypatch.setattr(
        connections,
        "meta_leads_app_id",
        lambda: "crm-app-id",
    )

    connections._verify_dashboard_connection(
        display_phone_number="+919995715997",
        phone_number_id="123456789",
        whatsapp_business_account_id="987654321",
        access_token=ACCESS_TOKEN,
    )

    assert len(calls) == 3
    assert calls[0][0].endswith("/v27.0/123456789")
    assert calls[0][1]["headers"]["Authorization"] == (
        f"Bearer {ACCESS_TOKEN}"
    )
    assert calls[1][0].endswith("/v27.0/987654321/phone_numbers")
    assert calls[2][0].endswith("/v27.0/987654321/subscribed_apps")


def test_dashboard_number_verification_rejects_non_coexistence_number(
    monkeypatch,
):
    class Response:
        ok = True

        @staticmethod
        def json():
            return {
                "id": "123456789",
                "display_phone_number": "+91 99957 15997",
                "is_on_biz_app": False,
                "platform_type": "CLOUD_API",
            }

    monkeypatch.setattr(
        connections.requests,
        "get",
        lambda *_args, **_kwargs: Response(),
    )
    monkeypatch.setattr(
        connections,
        "whatsapp_graph_api_version",
        lambda: "v27.0",
    )

    with pytest.raises(connections.HTTPException) as error:
        connections._verify_dashboard_connection(
            display_phone_number="+919995715997",
            phone_number_id="123456789",
            whatsapp_business_account_id="987654321",
            access_token=ACCESS_TOKEN,
        )

    assert error.value.status_code == 409


def test_dashboard_registration_cannot_reregister_sales_manager_number(
    monkeypatch,
):
    memory_engine = MemoryEngine()
    monkeypatch.setattr(connections, "engine", memory_engine)
    monkeypatch.setattr(
        connections,
        "whatsapp_embedded_signup_enabled",
        lambda: True,
    )
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123456789")
    monkeypatch.setenv("WHATSAPP_BUSINESS_ACCOUNT_ID", "987654321")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", ACCESS_TOKEN)
    main.app.dependency_overrides[connections.admin_user] = lambda: ADMIN

    response = TestClient(main.app).post(
        "/admin/settings/integrations/whatsapp/connections/register-dashboard",
        json={
            "display_phone_number": "+91 91435 00471",
            "phone_number_id": "123456789",
            "whatsapp_business_account_id": "987654321",
        },
    )

    assert response.status_code == 409
    assert memory_engine.connection.records == {}
