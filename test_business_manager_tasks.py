from datetime import datetime

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import backend.auth as auth
import backend.business_manager_tasks as manager_tasks
import backend.main as main


BM = {"user_id": 20, "user_type_id": 2, "status": 1}
SALES_PERSON = {"user_id": 22, "first_name": "Aisha", "last_name": "Agent"}
TASK_ROW = {
    "task_id": 91,
    "assigned_to": [22],
    "title": "Call customer",
    "description": "Discuss renewal",
    "task_type": 1,
    "task_type_name": "Call",
    "priority": 1,
    "priority_name": "HOT",
    "status": 0,
    "created_at": datetime(2026, 9, 16, 10, 0),
    "completed_at": None,
    "assigned_by": 20,
    "assigned_by_first_name": "Fathima",
    "assigned_by_last_name": "Manager",
}


class ScalarResult:
    def __init__(self, values):
        self.values = values

    def all(self):
        return [value[0] if isinstance(value, tuple) else value
                for value in self.values]


class Result:
    def __init__(self, rows=None, row=None, scalar=None, inserted_id=91,
                 rowcount=1):
        self.rows = rows or []
        self.row = row
        self.scalar = scalar
        self.inserted_primary_key = (inserted_id,)
        self.rowcount = rowcount

    def mappings(self):
        return self

    def all(self):
        return self.rows

    def first(self):
        return self.row or (self.rows[0] if self.rows else None)

    def one(self):
        return self.row or (self.rows[0] if self.rows else TASK_ROW)

    def scalar_one(self):
        return self.scalar

    def scalar_one_or_none(self):
        return self.scalar

    def scalars(self):
        return ScalarResult(self.rows)


class ManagerConnection:
    def __init__(self, allowed=(22,), task_exists=True):
        self.allowed = allowed
        self.notifications = []
        self.task_insert = None
        self.task_exists = task_exists
        self.delete_statements = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement):
        sql = str(statement)
        if statement.is_delete:
            self.delete_statements.append(statement)
            return Result(rowcount=1)
        if statement.is_insert:
            if "notification_table" in sql:
                self.notifications.append(statement)
            else:
                self.task_insert = statement
            return Result()
        if "FOR UPDATE" in sql:
            return Result(row=(91,) if self.task_exists else None)
        if statement.is_update:
            return Result(rowcount=1)
        if "notification_types" in sql:
            return Result(scalar=3)
        if "FROM tasks" in sql:
            return Result(rows=[TASK_ROW])
        if "task_types" in sql:
            return Result(row=(1,))
        if "priority" in sql:
            return Result(row=(1,))
        if "first_name" in sql:
            return Result(rows=[{**SALES_PERSON, "user_id": user_id}
                                for user_id in self.allowed])
        if "business_manager_assignments" in sql:
            return Result(rows=[(user_id,) for user_id in self.allowed])
        return Result(rows=[(22,)])


class ManagerEngine:
    def __init__(self, allowed=(22,), task_exists=True):
        self.connection = ManagerConnection(allowed, task_exists)

    def connect(self):
        return self.connection

    def begin(self):
        return self.connection


def setup_function():
    main.app.dependency_overrides.clear()
    main.app.dependency_overrides[manager_tasks.business_manager_user] = lambda: BM


def teardown_function():
    main.app.dependency_overrides.clear()


def test_options_are_scoped_to_authenticated_manager(monkeypatch):
    monkeypatch.setattr(manager_tasks, "engine", ManagerEngine())
    response = TestClient(main.app).get("/business-manager/tasks/options")
    assert response.status_code == 200
    assert response.json()["sales_persons"]


def test_other_manager_sales_person_is_rejected():
    connection = ManagerConnection(allowed=(99,))
    task = manager_tasks.BusinessManagerTaskInput(
        assigned_to=[22], title="Call", task_type=1, priority=1)
    with pytest.raises(HTTPException) as error:
        manager_tasks._validate_task_references(
            connection, task, BM["user_id"])
    assert error.value.status_code == 403


def test_create_uses_authenticated_manager_and_notifies_each_person(monkeypatch):
    engine = ManagerEngine(allowed=(22, 23))
    monkeypatch.setattr(manager_tasks, "engine", engine)
    response = TestClient(main.app).post(
        "/business-manager/tasks",
        json={
            "assigned_to": [22, 23],
            "title": "Call customer",
            "description": "Discuss renewal",
            "task_type": 1,
            "priority": 1,
            "assigned_by": 999,
        },
    )
    assert response.status_code == 201
    values = engine.connection.task_insert.compile().params
    assert values["assigned_to"] == [22, 23]
    assert values["assigned_by"] == BM["user_id"]
    assert len(engine.connection.notifications) == 2


def test_sales_person_cannot_access_business_manager_tasks():
    main.app.dependency_overrides[manager_tasks.business_manager_user] = (
        lambda: (_ for _ in ()).throw(HTTPException(
            status_code=403, detail="Business Manager access required")))
    response = TestClient(main.app).get("/business-manager/tasks")
    assert response.status_code == 403


def test_manager_delete_removes_owned_task_and_its_notifications(monkeypatch):
    engine = ManagerEngine()
    monkeypatch.setattr(manager_tasks, "engine", engine)

    response = TestClient(main.app).delete("/business-manager/tasks/91")

    assert response.status_code == 204
    assert len(engine.connection.delete_statements) == 2
    notification_delete, task_delete = engine.connection.delete_statements
    assert "notification_table.task_id" in str(notification_delete)
    assert set(notification_delete.compile().params.values()) == {91}
    assert "tasks.assigned_by" in str(task_delete)
    assert set(task_delete.compile().params.values()) == {91, BM["user_id"]}


def test_manager_cannot_delete_another_managers_task(monkeypatch):
    engine = ManagerEngine(task_exists=False)
    monkeypatch.setattr(manager_tasks, "engine", engine)

    response = TestClient(main.app).delete("/business-manager/tasks/91")

    assert response.status_code == 404
    assert engine.connection.delete_statements == []
