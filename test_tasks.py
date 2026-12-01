from datetime import datetime

from fastapi import HTTPException
from fastapi.testclient import TestClient

import backend.main as main
import backend.tasks as tasks


ADMIN = {"user_id": 41, "user_type_id": 1, "status": 1}
SALES_PERSON = {
    "user_id": 22,
    "first_name": "Aisha",
    "last_name": "Agent",
    "status": 1,
    "user_type_id": 3,
}
SECOND_SALES_PERSON = {
    "user_id": 23,
    "first_name": "Rahman",
    "last_name": "Person",
    "status": 1,
    "user_type_id": 3,
}
TASK_ROW = {
    "task_id": 91,
    "assigned_to": [22, 23],
    "assigned_first_name": "Aisha",
    "assigned_last_name": "Agent",
    "title": "Call customer",
    "description": "Discuss renewal",
    "task_type": 7,
    "task_type_name": "Call",
    "priority": 1,
    "priority_name": "HOT",
    "status": 0,
    "created_at": datetime(2026, 9, 16, 10, 0),
    "completed_at": None,
    "assigned_by": 41,
    "assigned_by_first_name": "Admin",
    "assigned_by_last_name": "User",
}


def test_task_response_preserves_timestamp_convention_string():
    row = {
        **TASK_ROW,
        "assigned_to_name": "Aisha Agent",
        "timestamp_metadata": {"created_at": "utc-v1"},
    }

    assert tasks._task_response(row)["timestamp_metadata"] == {
        "created_at": "utc-v1"
    }


class Result:
    def __init__(self, rows=None, row=None, scalar=None, inserted_id=91,
                 rowcount=None):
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
        return self.row

    def one(self):
        return self.row or TASK_ROW

    def scalar_one(self):
        return self.scalar

    def scalars(self):
        return ScalarResult(self.rows)


class ScalarResult:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return [row[0] if isinstance(row, tuple) else row for row in self.rows]


class TaskConnection:
    def __init__(self, sales_person=None, task_type=True, priority=True):
        self.sales_person = sales_person or SALES_PERSON
        self.task_type = task_type
        self.priority = priority
        self.task_insert = None
        self.notification_inserts = []
        self.update_statement = None
        self.delete_statements = []
        self.task_exists = True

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
                self.notification_inserts.append(statement)
            else:
                self.task_insert = statement
            return Result()
        if "FOR UPDATE" in sql:
            return Result(row=(91,) if self.task_exists else None)
        if statement.is_update:
            self.update_statement = statement
            return Result(rowcount=1)
        if "notification_types" in sql:
            return Result(scalar=3)
        if "FROM task_types" in sql:
            if "task_types.name" in sql:
                return Result(rows=[{"task_type_id": 7, "name": "Call"}])
            return Result(row=(7,) if self.task_type else None)
        if "FROM priority" in sql:
            if "priority.name" in sql:
                return Result(rows=[{"priority_id": 1, "name": "HOT"}])
            return Result(row=(1,) if self.priority else None)
        if "FROM tasks" in sql:
            return Result(rows=[TASK_ROW])
        if "first_name" in sql:
            return Result(rows=[
                {"user_id": 22, "first_name": "Aisha", "last_name": "Agent"},
                {"user_id": 23, "first_name": "Rahman", "last_name": "Person"},
            ])
        if "user_type_id" in sql:
            sales_persons = [] if not self.sales_person or (
                self.sales_person.get("status") != 1 or
                self.sales_person.get("user_type_id") != 3
            ) else [SALES_PERSON, SECOND_SALES_PERSON]
            return Result(rows=[(person["user_id"],) for person in sales_persons])
        return Result(rows=[{
            "user_id": 22,
            "first_name": "Aisha",
            "last_name": "Agent",
        }])


class TaskEngine:
    def __init__(self, **kwargs):
        self.connection = TaskConnection(**kwargs)

    def begin(self):
        return self.connection

    def connect(self):
        return self.connection


def setup_function():
    main.app.dependency_overrides.clear()
    main.app.dependency_overrides[tasks.admin_user] = lambda: ADMIN


def teardown_function():
    main.app.dependency_overrides.clear()


def test_admin_creates_task_with_authenticated_assigned_by(monkeypatch):
    engine = TaskEngine()
    monkeypatch.setattr(tasks, "engine", engine)

    response = TestClient(main.app).post(
        "/admin/tasks",
        json={
            "assigned_to": [22, 23],
            "title": "Call customer",
            "description": "Discuss renewal",
            "task_type": 7,
            "priority": 1,
            "assigned_by": 999,
        },
    )

    assert response.status_code == 201
    values = engine.connection.task_insert.compile().params
    assert values["assigned_to"] == [22, 23]
    assert values["assigned_by"] == 41
    assert values["status"] == 0
    assert values["completed_at"] is None
    assert len(engine.connection.notification_inserts) == 2
    notification_values = [
        statement.compile().params["sales_person_id"]
        for statement in engine.connection.notification_inserts
    ]
    assert notification_values == [22, 23]


def test_task_options_are_loaded_from_existing_masters(monkeypatch):
    monkeypatch.setattr(tasks, "engine", TaskEngine())

    response = TestClient(main.app).get("/admin/tasks/options")

    assert response.status_code == 200
    assert response.json()["task_types"] == [
        {"task_type_id": 7, "name": "Call"}]
    assert response.json()["priorities"] == [{"priority_id": 1, "name": "HOT"}]


def test_inactive_or_non_sales_person_cannot_be_assigned(monkeypatch):
    for sales_person in ({"user_id": 22}, {"user_id": 22, "status": 0}):
        monkeypatch.setattr(tasks, "engine", TaskEngine(
            sales_person=sales_person))
        response = TestClient(main.app).post(
            "/admin/tasks",
            json={"assigned_to": [22], "title": "Call", "task_type": 7,
                  "priority": 1},
        )
        assert response.status_code == 422


def test_invalid_task_type_and_priority_are_rejected(monkeypatch):
    for kwargs in ({"task_type": False}, {"priority": False}):
        monkeypatch.setattr(tasks, "engine", TaskEngine(**kwargs))
        response = TestClient(main.app).post(
            "/admin/tasks",
            json={"assigned_to": [22], "title": "Call", "task_type": 7,
                  "priority": 1},
        )
        assert response.status_code == 422


def test_duplicate_assignees_are_rejected(monkeypatch):
    monkeypatch.setattr(tasks, "engine", TaskEngine())
    response = TestClient(main.app).post(
        "/admin/tasks",
        json={"assigned_to": [22, 22], "title": "Call", "task_type": 7,
              "priority": 1},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "Assign To must not contain duplicate Sales Persons")


def test_task_list_resolves_all_assignee_names(monkeypatch):
    monkeypatch.setattr(tasks, "engine", TaskEngine())
    response = TestClient(main.app).get("/admin/tasks")

    assert response.status_code == 200
    assert response.json()["tasks"][0]["assigned_to"] == [22, 23]
    assert response.json()["tasks"][0]["assigned_to_name"] == (
        "Aisha Agent, Rahman Person")


def test_completing_and_reopening_updates_completed_at(monkeypatch):
    engine = TaskEngine()
    monkeypatch.setattr(tasks, "engine", engine)
    client = TestClient(main.app)
    payload = {"assigned_to": [22, 23], "title": "Call", "task_type": 7,
               "priority": 1, "status": 1}

    completed = client.patch("/admin/tasks/91", json=payload)
    completed_values = engine.connection.update_statement.compile().params
    reopened = client.patch("/admin/tasks/91", json={**payload, "status": 0})
    reopened_values = engine.connection.update_statement.compile().params

    assert completed.status_code == 200
    assert reopened.status_code == 200
    assert completed_values["status"] == 1
    assert completed_values["completed_at"] is not None
    assert reopened_values["status"] == 0
    assert reopened_values["completed_at"] is None


def test_non_admin_cannot_manage_tasks():
    def reject_non_admin():
        raise HTTPException(
            status_code=403, detail="Administrator access required")

    main.app.dependency_overrides[tasks.admin_user] = reject_non_admin
    response = TestClient(main.app).get("/admin/tasks")
    assert response.status_code == 403


def test_admin_delete_removes_task_and_only_linked_notifications(monkeypatch):
    engine = TaskEngine()
    monkeypatch.setattr(tasks, "engine", engine)

    response = TestClient(main.app).delete("/admin/tasks/91")

    assert response.status_code == 204
    assert len(engine.connection.delete_statements) == 2
    notification_delete, task_delete = engine.connection.delete_statements
    assert "DELETE FROM notification_table" in str(notification_delete)
    assert "notification_table.task_id" in str(notification_delete)
    assert set(notification_delete.compile().params.values()) == {91}
    assert "DELETE FROM tasks" in str(task_delete)
    assert "tasks.task_id" in str(task_delete)
    assert set(task_delete.compile().params.values()) == {91}


def test_admin_delete_returns_not_found_without_deleting_notifications(
    monkeypatch,
):
    engine = TaskEngine()
    engine.connection.task_exists = False
    monkeypatch.setattr(tasks, "engine", engine)

    response = TestClient(main.app).delete("/admin/tasks/999")

    assert response.status_code == 404
    assert engine.connection.delete_statements == []


def test_non_admin_cannot_delete_tasks():
    def reject_non_admin():
        raise HTTPException(
            status_code=403, detail="Administrator access required")

    main.app.dependency_overrides[tasks.admin_user] = reject_non_admin
    response = TestClient(main.app).delete("/admin/tasks/91")
    assert response.status_code == 403
