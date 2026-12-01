import json
from pathlib import Path

from fastapi.testclient import TestClient

import backend.main as main
import backend.whatsapp_import as whatsapp_import


ADMIN = {"user_id": 10, "user_type_id": 1, "status": 1}


class Cursor:
    def __init__(self, duplicate=None, source_id=7, existing_phone_rows=None):
        self.duplicate = duplicate
        self.source_id = source_id
        self.existing_phone_rows = list(existing_phone_rows or [])
        self.insert_values = None
        self.records = []
        self.result = None
        self.has_result = False
        self.rows = []
        self.rowcount = 1

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, query, params=None):
        if (
            "SELECT lead_id, phone, canonical_phone" in query
            and "FROM public.leads" in query
        ):
            self.rows = self.existing_phone_rows
        elif "WHERE meta_leadgen_id" in query:
            self.result = (self.duplicate,) if self.duplicate else None
            self.has_result = True
        elif "SELECT market_source_id" in query:
            self.result = (self.source_id,)
            self.has_result = True
        elif "INSERT INTO public.leads" in query:
            self.insert_values = params
            self.result = (42,)
            self.has_result = True
        elif "SELECT user_id" in query:
            self.rows = [(7,)]
        elif "nextval('public.lead_arrival_rotation_seq')" in query:
            self.result = (1,)
            self.has_result = True
        elif "nextval('public.lead_assignments_id_seq')" in query:
            self.result = (99,)
            self.has_result = True
        elif "SELECT COUNT(*), MIN(lead_id)" in query:
            self.result = (1, 42)
            self.has_result = True
        elif "SELECT n_id" in query:
            self.result = None
            self.has_result = True
        elif "INSERT INTO public.lead_assignments" in query:
            self.records.append(("assignment", params))
        elif "UPDATE public.leads" in query:
            self.records.append(("lead_assignee_sync", params))
        elif "INSERT INTO public.notification_table" in query:
            self.records.append(("notification", params))

    def fetchone(self):
        if self.has_result:
            result, self.result = self.result, None
            self.has_result = False
            return result
        if self.rows:
            return self.rows.pop(0)
        return None

    def fetchall(self):
        rows, self.rows = self.rows, []
        return rows


class Connection:
    def __init__(self, duplicate=None, source_id=7, existing_phone_rows=None):
        self.cursor_instance = Cursor(
            duplicate,
            source_id,
            existing_phone_rows,
        )
        self.commits = 0
        self.rollbacks = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def cursor(self):
        return self.cursor_instance

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def teardown_function():
    main.app.dependency_overrides.clear()


def client_with_admin(monkeypatch, duplicate=None, existing_phone_rows=None):
    connection = Connection(
        duplicate=duplicate,
        existing_phone_rows=existing_phone_rows,
    )
    monkeypatch.setattr(
        whatsapp_import.psycopg,
        "connect",
        lambda *args, **_kwargs: connection,
    )
    main.app.dependency_overrides[whatsapp_import.admin_user] = lambda: ADMIN
    return TestClient(main.app), connection


def payload(**overrides):
    data = {
        "lead_id": "TEST123",
        "full_name": "Sajila Test",
        "email": "sajilaanil@gmail.com",
        "phone": "+14155552671",
    }
    data.update(overrides)
    return data


def test_valid_import_inserts_whatsapp_lead(monkeypatch):
    client, connection = client_with_admin(monkeypatch)

    response = client.post("/admin/whatsapp/import", json=payload())

    assert response.status_code == 200
    assert response.json()["status"] == "imported"
    values = connection.cursor_instance.insert_values
    assert values["name"] == "Sajila Test"
    assert values["email"] == "sajilaanil@gmail.com"
    assert values["phone"] == "+14155552671"
    assert values["canonical_phone"] == "+14155552671"
    assert values["market_source_id"] == 7
    assert values["meta_leadgen_id"] == "TEST123"
    assert connection.commits == 1
    assert [kind for kind, _params in connection.cursor_instance.records] == [
        "assignment",
        "lead_assignee_sync",
        "notification",
    ]


def test_missing_required_field_is_rejected(monkeypatch):
    client, _connection = client_with_admin(monkeypatch)

    response = client.post("/admin/whatsapp/import", json=payload(phone=""))

    assert response.status_code == 422
    assert "required" in response.json()["detail"]


def test_local_phone_import_is_rejected(monkeypatch):
    client, connection = client_with_admin(monkeypatch)

    response = client.post(
        "/admin/whatsapp/import",
        json=payload(phone="4155552671"),
    )

    assert response.status_code == 422
    assert connection.cursor_instance.insert_values is None


def test_import_rejects_existing_canonical_phone(monkeypatch):
    client, connection = client_with_admin(
        monkeypatch,
        existing_phone_rows=[
            (42, "+14155552671", "+14155552671"),
        ],
    )

    response = client.post(
        "/admin/whatsapp/import",
        json=payload(phone="+1 415 555 2671"),
    )

    assert response.status_code == 409
    assert connection.cursor_instance.insert_values is None


def test_invalid_json_is_rejected(monkeypatch):
    client, _connection = client_with_admin(monkeypatch)

    response = client.post(
        "/admin/whatsapp/import",
        content='{"lead_id": "TEST123",',
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422


def test_duplicate_import_does_not_insert_again(monkeypatch):
    client, connection = client_with_admin(monkeypatch, duplicate=99)

    response = client.post("/admin/whatsapp/import", json=payload())

    assert response.status_code == 200
    assert response.json() == {
        "status": "duplicate",
        "message": "WhatsApp lead already imported.",
        "lead_id": "TEST123",
    }
    assert connection.cursor_instance.insert_values is None
    assert connection.commits == 0


def test_import_requires_authentication():
    response = TestClient(main.app).post(
        "/admin/whatsapp/import", json=payload()
    )
    assert response.status_code == 401


def test_whatsapp_fixture_contains_expected_18_leads():
    file_path = Path(__file__).parent / "test_data" / "whatsapp_lead.json"
    leads = json.loads(file_path.read_text(encoding="utf-8"))

    assert isinstance(leads, list)
    assert len(leads) == 18
    assert leads[0]["lead_id"] == "TEST001"
    assert leads[-1]["lead_id"] == "TEST018"
