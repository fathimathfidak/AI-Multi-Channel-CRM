from datetime import datetime

from fastapi.testclient import TestClient

import backend.business_manager_follow_ups as follow_ups
import backend.main as main


MANAGER = {"user_id": 11, "user_type_id": 2, "status": 1}
ELIGIBLE = [
    {"lead_id": 101, "company": "Alpha", "name": "A", "email": None,
     "phone": None, "sales_person_id": 21, "sales_person_first_name": "Sales",
     "sales_person_last_name": "One"},
    {"lead_id": 102, "company": "Beta", "name": "B", "email": None,
     "phone": None, "sales_person_id": 22, "sales_person_first_name": "Sales",
     "sales_person_last_name": "Two"},
]
LIST_ROW = {
    "follow_id": 501,
    "lead_id": 101,
    "lead_name": "A",
    "sales_person_first_name": "Sales",
    "sales_person_last_name": "One",
    "f_datetime": datetime(2026, 9, 17, 10, 0),
    "follow_up_type_name": "Call",
    "status_name": "Open",
    "purpose_name": "Retention",
    "notes": "Call back",
    "next_datetime": datetime(2026, 9, 18, 10, 0),
    "created_by": 11,
    "created_at": datetime(2026, 9, 17, 9, 0),
}


class Result:
    def __init__(self, rows=None): self.rows = rows or []
    def mappings(self): return self
    def all(self): return self.rows
    def first(self): return self.rows[0] if self.rows else None


class Connection:
    def __init__(self): self.inserts = []
    def __enter__(self): return self
    def __exit__(self, *_args): return False

    def execute(self, statement):
        sql = str(statement)
        if statement.is_insert:
            self.inserts.append(statement)
            return Result()
        if "business_manager_assignments" in sql:
            return Result(ELIGIBLE)
        return Result([{"follow_up_type_id": 1}])


class Engine:
    def __init__(self): self.connection = Connection()
    def connect(self): return self.connection
    def begin(self): return self.connection


class FollowUpListConnection(Connection):
    def __init__(self):
        super().__init__()
        self.statement = None

    def execute(self, statement):
        self.statement = statement
        if "follow_ups.follow_id" in str(statement):
            manager_id = next(
                value for value in statement.compile().params.values()
                if value in (11, 12)
            )
            return Result([LIST_ROW] if manager_id == 11 else [])
        return super().execute(statement)


class FollowUpListEngine(Engine):
    def __init__(self):
        self.connection = FollowUpListConnection()


def setup_function():
    main.app.dependency_overrides.clear()
    main.app.dependency_overrides[follow_ups.business_manager_user] = lambda: MANAGER


def teardown_function(): main.app.dependency_overrides.clear()


def payload(lead_ids):
    return {
        "lead_ids": lead_ids,
        "f_datetime": "2026-09-17T10:00:00",
        "f_type": 1,
        "f_status": 1,
        "f_notes": "Call back",
        "f_next_datetime": None,
        "f_purpose": 1,
    }


def test_options_only_return_manager_leads(monkeypatch):
    engine = Engine()
    monkeypatch.setattr(follow_ups, "engine", engine)
    response = TestClient(main.app).get("/business-manager/follow-ups/options")
    assert response.status_code == 200
    assert [lead["lead_id"] for lead in response.json()["leads"]] == [101, 102]


def test_list_returns_related_follow_up_data_for_authenticated_manager(monkeypatch):
    engine = FollowUpListEngine()
    monkeypatch.setattr(follow_ups, "engine", engine)
    response = TestClient(main.app).get("/business-manager/follow-ups")

    assert response.status_code == 200
    assert response.json() == {"follow_ups": [{
        "follow_id": 501,
        "lead_id": 101,
        "lead_name": "A",
        "sales_person_name": "Sales One",
        "f_datetime": "2026-09-17T10:00:00",
        "follow_up_type_name": "Call",
        "status_name": "Open",
        "purpose_name": "Retention",
        "notes": "Call back",
        "next_datetime": "2026-09-18T10:00:00",
        "created_by": 11,
        "created_at": "2026-09-17T09:00:00",
    }]}
    assert "follow_ups.created_by" in str(engine.connection.statement)
    assert 11 in engine.connection.statement.compile().params.values()


def test_list_does_not_return_another_managers_follow_ups(monkeypatch):
    engine = FollowUpListEngine()
    monkeypatch.setattr(follow_ups, "engine", engine)
    main.app.dependency_overrides[follow_ups.business_manager_user] = (
        lambda: {"user_id": 12, "user_type_id": 2, "status": 1})

    response = TestClient(main.app).get("/business-manager/follow-ups")

    assert response.status_code == 200
    assert response.json() == {"follow_ups": []}
    assert 12 in engine.connection.statement.compile().params.values()


def test_create_fans_out_followups_and_notifications(monkeypatch):
    engine = Engine()
    monkeypatch.setattr(follow_ups, "engine", engine)
    response = TestClient(main.app).post(
        "/business-manager/follow-ups", json=payload([101, 102]))
    assert response.status_code == 201
    assert response.json() == {"created": 2}
    assert len(engine.connection.inserts) == 4
    follow_up_inserts = [
        item for item in engine.connection.inserts if "follow_ups" in str(item)]
    notification_inserts = [
        item for item in engine.connection.inserts if "notification_table" in str(item)]
    assert len(follow_up_inserts) == 2
    assert len(notification_inserts) == 2
    assert all(item.compile().params["created_by"]
               == 11 for item in follow_up_inserts)
    assert {item.compile().params["f_lead_id"]
            for item in follow_up_inserts} == {101, 102}
    assert {item.compile().params["sales_person_id"]
            for item in notification_inserts} == {21, 22}
    assert all(item.compile().params["type"] ==
               2 for item in notification_inserts)


def test_create_rejects_foreign_lead_without_inserts(monkeypatch):
    engine = Engine()
    monkeypatch.setattr(follow_ups, "engine", engine)
    response = TestClient(main.app).post(
        "/business-manager/follow-ups", json=payload([999]))
    assert response.status_code == 403
    assert engine.connection.inserts == []
