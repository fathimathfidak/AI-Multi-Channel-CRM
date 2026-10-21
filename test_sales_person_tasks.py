from datetime import datetime

from fastapi import HTTPException
from fastapi.testclient import TestClient

import backend.auth as auth
import backend.main as main
import backend.sales_person_tasks as sales_tasks


SALES = {"user_id": 22, "user_type_id": 3, "status": 1}
TASK_ROW = {
    "task_id": 91,
    "assigned_to": [22, 23],
    "title": "Call customer",
    "description": "Discuss renewal",
    "task_type": 1,
    "task_type_name": "Call",
    "priority": 1,
    "priority_name": "HOT",
    "status": 0,
    "created_at": datetime(2026, 9, 16, 10, 0),
    "completed_at": None,
}


class Result:
    def __init__(self, rows=None, row=None, scalar=None, rowcount=1):
        self.rows = rows or []
        self.row = row
        self.scalar = scalar
        self.rowcount = rowcount

    def mappings(self): return self
    def all(self): return self.rows
    def first(self): return self.row or (self.rows[0] if self.rows else None)
    def one(self): return self.row or (self.rows[0] if self.rows else TASK_ROW)
    def scalars(self): return self
    def scalar_one_or_none(self): return self.scalar


class SalesTaskConnection:
    def __init__(self):
        self.update_statement = None

    def __enter__(self): return self
    def __exit__(self, *_args): return False

    def execute(self, statement):
        sql = str(statement)
        if statement.is_update:
            self.update_statement = statement
            return Result(rowcount=1)
        if "FROM tasks" in sql:
            return Result(rows=[TASK_ROW])
        if "first_name" in sql:
            return Result(rows=[{"user_id": 22, "first_name": "Aisha", "last_name": "Agent"}, {"user_id": 23, "first_name": "Rahman", "last_name": "Person"}])
        if "notification_types" in sql:
            return Result(rows=[(3,)])
        if "notification_table" in sql:
            return Result(rows=[])
        return Result(row=(1,))


class SalesTaskEngine:
    def __init__(self): self.connection = SalesTaskConnection()
    def connect(self): return self.connection
    def begin(self): return self.connection


NOTIFICATION_ROWS = [
    {
        "n_id": 101,
        "type": 1,
        "lead_id": 78,
        "task_id": None,
        "title": "New Lead Assigned",
        "message": "You have 1 new lead assigned to you.",
        "created_datetime": datetime(2026, 9, 17, 10, 0),
        "is_read": False,
    },
    {
        "n_id": 102,
        "type": 3,
        "lead_id": None,
        "task_id": 91,
        "title": "New Task Assigned",
        "message": "You have a new task assigned to you.",
        "created_datetime": datetime(2026, 9, 17, 10, 1),
        "is_read": False,
    },
    {
        "n_id": 103,
        "type": 2,
        "lead_id": 79,
        "task_id": None,
        "title": "New Follow-Up Assigned",
        "message": "You have a new follow-up assigned to you.",
        "created_datetime": datetime(2026, 9, 17, 10, 2),
        "is_read": False,
    },
]


class NotificationConnection:
    def __init__(self): self.statement = None

    def __enter__(self): return self
    def __exit__(self, *_args): return False

    def execute(self, statement):
        self.statement = statement
        return Result(rows=NOTIFICATION_ROWS)


class NotificationEngine:
    def __init__(self): self.connection = NotificationConnection()
    def connect(self): return self.connection


def setup_function():
    main.app.dependency_overrides.clear()
    main.app.dependency_overrides[sales_tasks.sales_person_user] = lambda: SALES


def teardown_function(): main.app.dependency_overrides.clear()


def test_sales_person_sees_tasks_containing_authenticated_id(monkeypatch):
    monkeypatch.setattr(sales_tasks, "engine", SalesTaskEngine())
    response = TestClient(main.app).get("/sales-person/tasks")
    assert response.status_code == 200
    assert response.json()["tasks"][0]["task_id"] == 91
    assert "assigned_to" not in response.json()["tasks"][0]


def test_sales_person_task_detail_is_role_scoped(monkeypatch):
    monkeypatch.setattr(sales_tasks, "engine", SalesTaskEngine())
    response = TestClient(main.app).get("/sales-person/tasks/91")
    assert response.status_code == 200
    assert response.json()["task"]["title"] == "Call customer"


def test_sales_person_completion_uses_authenticated_assignment(monkeypatch):
    engine = SalesTaskEngine()
    monkeypatch.setattr(sales_tasks, "engine", engine)
    response = TestClient(main.app).patch(
        "/sales-person/tasks/91", json={"status": 1})
    assert response.status_code == 200
    values = engine.connection.update_statement.compile().params
    assert values["status"] == 1
    assert values["completed_at"] is not None


def test_non_sales_person_is_rejected():
    main.app.dependency_overrides[sales_tasks.sales_person_user] = (
        lambda: (_ for _ in ()).throw(HTTPException(
            status_code=403, detail="Sales Person access required")))
    response = TestClient(main.app).get("/sales-person/tasks")
    assert response.status_code == 403


def test_sales_person_notifications_include_leads_and_tasks(monkeypatch):
    engine = NotificationEngine()
    monkeypatch.setattr(sales_tasks, "engine", engine)

    response = TestClient(main.app).get("/sales-person/notifications")

    assert response.status_code == 200
    assert response.json()["notifications"] == [
        {
            "notification_id": 101,
            "type": 1,
            "lead_id": 78,
            "task_id": None,
            "title": "New Lead Assigned",
            "message": "You have 1 new lead assigned to you.",
            "created_at": "2026-09-17T10:00:00",
            "is_read": False,
        },
        {
            "notification_id": 102,
            "type": 3,
            "lead_id": None,
            "task_id": 91,
            "title": "New Task Assigned",
            "message": "You have a new task assigned to you.",
            "created_at": "2026-09-17T10:01:00",
            "is_read": False,
        },
        {
            "notification_id": 103,
            "type": 2,
            "lead_id": 79,
            "task_id": None,
            "title": "New Follow-Up Assigned",
            "message": "You have a new follow-up assigned to you.",
            "created_at": "2026-09-17T10:02:00",
            "is_read": False,
        },
    ]


def test_sales_person_notification_query_scopes_unread_valid_resources(monkeypatch):
    engine = NotificationEngine()
    monkeypatch.setattr(sales_tasks, "engine", engine)

    response = TestClient(main.app).get("/sales-person/notifications")

    assert response.status_code == 200
    statement = str(engine.connection.statement)
    assert "notification_table.sales_person_id" in statement
    assert "notification_table.is_read" in statement
    assert "notification_table.lead_id IS NOT NULL" in statement
    assert "notification_table.task_id IS NOT NULL" in statement
    assert set(engine.connection.statement.compile().params.values()) == {
        1, 2, 3, 22}
