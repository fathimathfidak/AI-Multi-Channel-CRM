from datetime import date, datetime

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

import backend.business_manager_dashboard as dashboard
import backend.main as main


MANAGER = {
    "user_id": 20,
    "first_name": "Fathima",
    "last_name": "Manager",
    "email": "manager@example.com",
    "phone": None,
    "user_type_id": 2,
    "status": 1,
}


class Result:
    def __init__(self, rows=None):
        self.rows = rows or []

    def mappings(self):
        return self

    def one(self):
        return self.rows[0]

    def all(self):
        return self.rows


class DashboardConnection:
    def __init__(self):
        self.queries = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement, parameters):
        sql = str(statement)
        self.queries.append((sql, parameters))
        if "business_manager_dashboard_summary" in sql:
            return Result([{
                "total_salespersons": 2,
                "total_assigned_leads": 4,
                "new_leads": 1,
                "pending_leads": 3,
                "converted_leads": 1,
                "contacted_leads": 1,
                "in_progress_leads": 1,
                "not_converted_leads": 1,
            }])
        if "business_manager_dashboard_salespersons" in sql:
            return Result([{
                "user_id": 22,
                "first_name": "Aisha",
                "last_name": "Agent",
                "total_assigned_leads": 4,
                "pending_leads": 3,
                "converted_leads": 1,
                "followups": 2,
            }])
        if "business_manager_dashboard_followup_stats" in sql:
            return Result([{
                "pending": 3,
                "overdue": 2,
                "completed": 1,
                "today": 1,
            }])
        if "business_manager_dashboard_today_followups" in sql:
            return Result([{
                "follow_id": 81,
                "lead_id": 101,
                "lead_name": "A Lead",
                "followup_type": "Call",
                "scheduled_at": datetime(2026, 9, 17, 11),
                "status": "Pending",
                "is_overdue": False,
                "salesperson_id": 22,
                "salespersons": "Aisha Agent",
            }])
        if "business_manager_dashboard_tasks" in sql:
            return Result([{
                "task_id": 91,
                "title": "Call customer",
                "description": "Discuss renewal",
                "status": 0,
                "created_at": datetime(2026, 9, 16, 10),
                "completed_at": None,
                "task_type_name": "Call",
                "priority_name": "HIGH",
                "salespersons": "Aisha Agent",
            }])
        if "business_manager_dashboard_recent_activities" in sql:
            return Result([{
                "id": "lead-101",
                "activity_type": "lead_assigned",
                "description": "New lead assigned: A Lead",
                "created_at": datetime(2026, 9, 17, 10),
                "lead_id": 101,
                "task_id": None,
            }])
        raise AssertionError(f"Unexpected dashboard query: {sql}")


class DashboardEngine:
    def __init__(self):
        self.connection = DashboardConnection()

    def connect(self):
        return self.connection


@pytest.fixture(autouse=True)
def business_manager_auth():
    main.app.dependency_overrides.clear()
    main.app.dependency_overrides[dashboard.business_manager_user] = (
        lambda: MANAGER
    )
    yield
    main.app.dependency_overrides.clear()


def test_business_manager_dashboard_returns_scoped_team_data(monkeypatch):
    test_engine = DashboardEngine()
    monkeypatch.setattr(dashboard, "engine", test_engine)

    response = TestClient(main.app).get(
        "/business-manager/dashboard?period=last_month"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["manager"] == {
        "first_name": "Fathima",
        "last_name": "Manager",
    }
    assert body["summary"] == {
        "total_salespersons": 2,
        "total_assigned_leads": 4,
        "new_leads": 1,
        "pending_leads": 3,
        "converted_leads": 1,
    }
    assert body["pipeline"] == [
        {"label": "Contacted", "count": 1, "percentage": 25.0},
        {"label": "In Progress", "count": 1, "percentage": 25.0},
        {"label": "Converted", "count": 1, "percentage": 25.0},
        {"label": "Lost / Not Converted", "count": 1, "percentage": 25.0},
    ]
    assert body["salespersons"][0]["user_id"] == 22
    assert body["followups"]["today"][0]["lead_id"] == 101
    assert body["tasks"][0]["priority_name"] == "HIGH"
    assert body["recent_activities"][0]["activity_type"] == "lead_assigned"
    assert all(
        parameters["manager_id"] == MANAGER["user_id"]
        for _sql, parameters in test_engine.connection.queries
    )
    assert all(
        "business_manager_assignments" in sql
        and "assignment.business_manager_id = :manager_id" in sql
        and "assignment.unassigned_at IS NULL" in sql
        for sql, _parameters in test_engine.connection.queries
    )
    summary_parameters = test_engine.connection.queries[0][1]
    assert (
        summary_parameters["start_date"],
        summary_parameters["end_date"],
    ) == dashboard._dashboard_period_bounds(
        "last_month",
        datetime.now().date(),
    )


@pytest.mark.parametrize(
    ("period", "expected_start", "expected_end"),
    [
        ("this_month", datetime(2026, 9, 1), datetime(2026, 10, 1)),
        ("last_month", datetime(2025, 12, 1), datetime(2026, 1, 1)),
        ("this_week", datetime(2026, 9, 14), datetime(2026, 9, 21)),
        ("this_year", datetime(2026, 1, 1), datetime(2027, 1, 1)),
    ],
)
def test_business_manager_dashboard_period_bounds(
    period,
    expected_start,
    expected_end,
):
    today = date(2026, 9, 17) if period != "last_month" else date(2026, 1, 7)
    assert dashboard._dashboard_period_bounds(period, today) == (
        expected_start,
        expected_end,
    )


def test_business_manager_dashboard_rejects_unsupported_period():
    response = TestClient(main.app).get(
        "/business-manager/dashboard?period=all_time"
    )
    assert response.status_code == 422


def test_non_business_manager_cannot_load_business_manager_dashboard():
    main.app.dependency_overrides[dashboard.business_manager_user] = (
        lambda: (_ for _ in ()).throw(HTTPException(
            status_code=403,
            detail="Business Manager access required",
        ))
    )
    response = TestClient(main.app).get("/business-manager/dashboard")
    assert response.status_code == 403
