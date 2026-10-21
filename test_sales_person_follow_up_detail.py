from datetime import datetime

from fastapi.testclient import TestClient

import backend.main as main
import backend.sales_person_tasks as sales_tasks


SALES = {"user_id": 19, "user_type_id": 3, "status": 1}
DETAIL_ROW = {
    "follow_id": 8,
    "lead_id": 83,
    "lead_name": "Test Lead Six",
    "lead_email": "lead@example.com",
    "lead_phone": "555-0100",
    "sales_person_id": 19,
    "sales_person_first_name": "Sales",
    "sales_person_last_name": "Person",
    "sales_person_email": "sales@example.com",
    "f_datetime": datetime(2026, 9, 18, 13, 19),
    "f_next_datetime": None,
    "type_name": "Call",
    "status_name": "Assigned",
    "purpose_name": "Retention",
    "f_notes": "Call back",
    "created_by": 11,
    "creator_first_name": "Business",
    "creator_last_name": "Manager",
    "creator_email": "manager@example.com",
    "created_at": datetime(2026, 9, 17, 9, 0),
}


class Result:
    def __init__(self, row=None): self.row = row
    def mappings(self): return self
    def first(self): return self.row


class Connection:
    def __init__(self, row=None):
        self.row = row
        self.statement = None

    def __enter__(self): return self
    def __exit__(self, *_args): return False

    def execute(self, statement):
        self.statement = statement
        return Result(self.row)


class Engine:
    def __init__(self, row=None): self.connection = Connection(row)
    def connect(self): return self.connection


def setup_function():
    main.app.dependency_overrides.clear()
    main.app.dependency_overrides[
        sales_tasks.sales_person_user] = lambda: SALES


def teardown_function(): main.app.dependency_overrides.clear()


def test_sales_person_can_view_exact_follow_up(monkeypatch):
    engine = Engine(DETAIL_ROW)
    monkeypatch.setattr(sales_tasks, "engine", engine)

    response = TestClient(main.app).get("/sales-person/follow-ups/8")

    assert response.status_code == 200
    assert response.json()["follow_up"]["follow_id"] == 8
    assert response.json()["follow_up"]["lead_id"] == 83
    assert "follow_ups.follow_id =" in str(engine.connection.statement)
    assert 8 in engine.connection.statement.compile().params.values()
    assert 19 in engine.connection.statement.compile().params.values()


def test_same_lead_follow_ups_use_different_ids(monkeypatch):
    first_engine = Engine({**DETAIL_ROW, "follow_id": 8})
    monkeypatch.setattr(sales_tasks, "engine", first_engine)
    first = TestClient(main.app).get("/sales-person/follow-ups/8")

    second_engine = Engine({**DETAIL_ROW, "follow_id": 9})
    monkeypatch.setattr(sales_tasks, "engine", second_engine)
    second = TestClient(main.app).get("/sales-person/follow-ups/9")

    assert first.json()["follow_up"]["follow_id"] == 8
    assert second.json()["follow_up"]["follow_id"] == 9


def test_unassigned_sales_person_cannot_view_follow_up(monkeypatch):
    engine = Engine(None)
    monkeypatch.setattr(sales_tasks, "engine", engine)

    response = TestClient(main.app).get("/sales-person/follow-ups/8")

    assert response.status_code == 404
    assert response.json()["detail"] == "Follow-Up not found"
