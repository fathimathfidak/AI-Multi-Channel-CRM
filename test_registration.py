import pytest
from fastapi.testclient import TestClient

import backend.main as main
import backend.auth as auth


class InsertResult:
    inserted_primary_key = (42,)


class SelectResult:
    def __init__(self, existing=None, created=None):
        self.existing = existing
        self.created = created
        self.is_final_lookup = False

    def first(self):
        return self.created if self.is_final_lookup else self.existing

    def mappings(self):
        self.is_final_lookup = True
        return self


class RegistrationConnection:
    def __init__(self, existing=None):
        self.existing = existing
        self.insert_statement = None

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement):
        if statement.is_insert:
            self.insert_statement = statement
            return InsertResult()
        if statement.is_select:
            insert_values = (
                self.insert_statement.compile().params
                if self.insert_statement is not None
                else {}
            )
            created = {
                "user_id": 42,
                "first_name": insert_values.get("first_name", "Taylor"),
                "last_name": insert_values.get("last_name", "Agent"),
                "email": insert_values.get("email", "taylor@example.com"),
                "phone": insert_values.get("phone", "+15550000001"),
                "password": "hashed-password",
                "user_type_id": insert_values.get("user_type_id", 3),
                "status": 1,
            }
            return SelectResult(self.existing, created)
        raise AssertionError("Unexpected SQL statement")


class RegistrationEngine:
    def __init__(self, existing=None):
        self.connection = RegistrationConnection(existing)

    def begin(self):
        return self.connection


def payload(**overrides):
    result = {
        "first_name": "Taylor",
        "last_name": "Agent",
        "email": "taylor@example.com",
        "phone": "+15550000001",
        "password": "Strong-password-123",
        "user_type_id": 3,
    }
    result.update(overrides)
    return result


def test_public_registration_creates_sales_person_with_hashed_password(
    monkeypatch,
):
    engine = RegistrationEngine()
    monkeypatch.setattr(main, "engine", engine)

    response = TestClient(main.app).post(
        "/auth/register", json=payload()
    )

    assert response.status_code == 201
    values = engine.connection.insert_statement.compile().params
    assert values["user_type_id"] == 3
    assert "status" not in values
    assert "created_by" not in values
    assert "updated_by" not in values
    assert values["password"] != payload()["password"]
    assert auth.password_hash.verify(payload()["password"], values["password"])
    assert "password" not in response.text
    assert "password_hash" not in response.text


def test_public_registration_creates_business_manager(monkeypatch):
    engine = RegistrationEngine()
    monkeypatch.setattr(main, "engine", engine)

    response = TestClient(main.app).post(
        "/auth/register", json=payload(user_type_id=2)
    )

    assert response.status_code == 201
    values = engine.connection.insert_statement.compile().params
    assert values["user_type_id"] == 2
    assert response.json()["user"]["user_type_id"] == 2


@pytest.mark.parametrize("role_id", [1, 0, 4, 99])
def test_public_registration_rejects_invalid_roles(role_id):
    response = TestClient(main.app).post(
        "/auth/register", json=payload(user_type_id=role_id)
    )

    assert response.status_code == 422


def test_public_registration_rejects_duplicate_email(monkeypatch):
    engine = RegistrationEngine(existing={"user_id": 7})
    monkeypatch.setattr(main, "engine", engine)

    response = TestClient(main.app).post(
        "/auth/register", json=payload()
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "Email already exists"
    assert engine.connection.insert_statement is None


def test_public_registration_rejects_confirm_password_and_unknown_fields():
    response = TestClient(main.app).post(
        "/auth/register", json=payload(confirm_password=payload()["password"])
    )

    assert response.status_code == 422


@pytest.mark.parametrize("field", [
    "first_name", "last_name", "email", "phone", "password", "user_type_id"
])
def test_public_registration_requires_all_fields(field):
    request = payload()
    del request[field]

    response = TestClient(main.app).post("/auth/register", json=request)

    assert response.status_code == 422


def test_public_registration_rejects_invalid_email():
    response = TestClient(main.app).post(
        "/auth/register", json=payload(email="not-an-email")
    )

    assert response.status_code == 422
