from datetime import date, datetime

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

import backend.auth as auth
import backend.main as main
import backend.sales_person_tasks as sales_tasks


SALES = {
    "user_id": 22,
    "first_name": "Aisha",
    "last_name": None,
    "user_type_id": 3,
    "status": 1,
}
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
    def scalar_one(self): return self.scalar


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


class DashboardConnection:
    def __init__(self):
        self.statements = []

    def __enter__(self): return self
    def __exit__(self, *_args): return False

    def execute(self, statement, parameters=None):
        sql = str(statement)
        self.statements.append((sql, parameters))
        if "salesperson_dashboard_summary" in sql:
            return Result(rows=[{
                "total_leads": 4,
                "new_leads": 2,
                "converted_leads": 1,
                "pending_leads": 3,
            }])
        if "salesperson_dashboard_followup_stats" in sql:
            return Result(rows=[{
                "pending": 5,
                "overdue": 2,
                "completed": 1,
                "today": 1,
            }])
        if "salesperson_dashboard_today_followups" in sql:
            return Result(rows=[
                {
                    "follow_id": 8,
                    "lead_id": 78,
                    "lead_name": "Overdue lead",
                    "followup_type": "CALL",
                    "scheduled_at": datetime(2026, 9, 17, 9, 0),
                    "status": "Pending",
                    "is_overdue": True,
                    "is_today": False,
                },
                {
                    "follow_id": 9,
                    "lead_id": 79,
                    "lead_name": "Today's lead",
                    "followup_type": "WHATS UP",
                    "scheduled_at": datetime(2026, 9, 17, 11, 0),
                    "status": "Assigned",
                    "is_overdue": False,
                    "is_today": True,
                },
            ])
        if "salesperson_dashboard_pending_tasks" in sql:
            return Result(rows=[{
                "task_id": 91,
                "title": "Call customer",
                "description": "Discuss renewal",
                "status": 0,
                "created_at": datetime(2026, 9, 16, 10, 0),
                "task_type_name": "Call",
                "priority_name": "HOT",
            }])
        if "salesperson_dashboard_recent_activities" in sql:
            return Result(rows=[{
                "id": "task-completed-91",
                "activity_type": "task_completed",
                "description": "Task completed: Call customer",
                "created_at": datetime(2026, 9, 17, 10, 0),
                "lead_id": None,
                "task_id": 91,
            }])
        raise AssertionError(f"Unexpected dashboard query: {sql}")


class DashboardEngine:
    def __init__(self): self.connection = DashboardConnection()
    def connect(self): return self.connection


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
        "read_at": None,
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
        "read_at": None,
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
        "read_at": None,
    },
    {
        "n_id": 104,
        "type": 4,
        "lead_id": 84,
        "task_id": None,
        "title": "Call the customer",
        "message": "Call the customer about the assigned lead.",
        "created_datetime": datetime(2026, 9, 17, 10, 15),
        "is_read": False,
        "read_at": None,
    },
]


class NotificationConnection:
    def __init__(self):
        self.statement = None
        self.statements = []

    def __enter__(self): return self
    def __exit__(self, *_args): return False

    def execute(self, statement):
        self.statement = statement
        self.statements.append(statement)
        if "count(*)" in str(statement):
            return Result(scalar=4)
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


def test_salesperson_dashboard_returns_scoped_real_data_shape(monkeypatch):
    engine = DashboardEngine()
    monkeypatch.setattr(sales_tasks, "engine", engine)

    response = TestClient(main.app).get(
        "/sales-person/dashboard?period=last_month")

    assert response.status_code == 200
    body = response.json()
    assert body["salesperson"] == {
        "first_name": "Aisha",
        "last_name": None,
    }
    assert body["period"] == "last_month"
    assert body["summary"] == {
        "total_leads": 4,
        "new_leads": 2,
        "pending_leads": 3,
        "converted_leads": 1,
    }
    assert body["pipeline"] == [
        {"label": "Not converted", "count": 3, "percentage": 75.0},
        {"label": "Converted", "count": 1, "percentage": 25.0},
    ]
    assert body["followups"]["pending"] == 5
    assert body["followups"]["overdue"] == 2
    assert body["followups"]["completed"] == 1
    assert body["followups"]["today_count"] == 1
    assert body["followups"]["completed_period_basis"] == "scheduled_date"
    assert [item["lead_name"] for item in body["followups"]["today"]] == [
        "Overdue lead",
        "Today's lead",
    ]
    assert body["pending_tasks"][0]["task_id"] == 91
    assert body["recent_activities"][0]["activity_type"] == "task_completed"
    assert all(
        parameters["sales_person_id"] == SALES["user_id"]
        for _statement, parameters in engine.connection.statements
    )
    summary_parameters = engine.connection.statements[0][1]
    expected_bounds = sales_tasks._dashboard_period_bounds(
        "last_month",
        datetime.now().date(),
    )
    assert (
        summary_parameters["start_date"],
        summary_parameters["end_date"],
    ) == expected_bounds


@pytest.mark.parametrize(
    ("period", "expected_start", "expected_end"),
    [
        ("this_month", datetime(2026, 9, 1), datetime(2026, 10, 1)),
        ("last_month", datetime(2025, 12, 1), datetime(2026, 1, 1)),
        ("this_week", datetime(2026, 9, 14), datetime(2026, 9, 21)),
        ("this_year", datetime(2026, 1, 1), datetime(2027, 1, 1)),
    ],
)
def test_dashboard_period_bounds(period, expected_start, expected_end):
    today = date(2026, 9, 17) if period != "last_month" else date(2026, 1, 7)
    assert sales_tasks._dashboard_period_bounds(period, today) == (
        expected_start,
        expected_end,
    )


def test_salesperson_dashboard_rejects_unsupported_period():
    response = TestClient(main.app).get(
        "/sales-person/dashboard?period=all_time")
    assert response.status_code == 422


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
            "timestamp_metadata": {},
            "is_read": False,
            "read_at": None,
        },
        {
            "notification_id": 102,
            "type": 3,
            "lead_id": None,
            "task_id": 91,
            "title": "New Task Assigned",
            "message": "You have a new task assigned to you.",
            "created_at": "2026-09-17T10:01:00",
            "timestamp_metadata": {},
            "is_read": False,
            "read_at": None,
        },
        {
            "notification_id": 103,
            "type": 2,
            "lead_id": 79,
            "task_id": None,
            "title": "New Follow-Up Assigned",
            "message": "You have a new follow-up assigned to you.",
            "created_at": "2026-09-17T10:02:00",
            "timestamp_metadata": {},
            "is_read": False,
            "read_at": None,
        },
        {
            "notification_id": 104,
            "type": 4,
            "lead_id": 84,
            "task_id": None,
            "title": "Call the customer",
            "message": "Call the customer about the assigned lead.",
            "created_at": "2026-09-17T10:15:00",
            "timestamp_metadata": {},
            "is_read": False,
            "read_at": None,
        },
    ]
    assert response.json()["unread_count"] == 4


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
    assert {
        1, 2, 3, 22, "assignment_reminder"
    }.issubset(set(engine.connection.statement.compile().params.values()))


def test_notification_read_state_can_be_toggled(monkeypatch):
    engine = SalesTaskEngine()
    monkeypatch.setattr(sales_tasks, "engine", engine)

    response = TestClient(main.app).patch(
        "/sales-person/notifications/101/unread")

    assert response.status_code == 200
    assert response.json() == {"read": False}
    values = engine.connection.update_statement.compile().params
    assert values["is_read"] is False
    assert values["read_at"] is None
