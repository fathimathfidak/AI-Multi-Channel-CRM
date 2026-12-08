from datetime import datetime
from decimal import Decimal

from fastapi.testclient import TestClient

import backend.company_reports as company_reports
import backend.main as main
from backend.auth import current_user
from backend.date_time import normalize_datetime_input


ADMIN = {"user_id": 5, "user_type_id": 1, "status": 1}
SALES_PERSON = {"user_id": 6, "user_type_id": 3, "status": 1}


class Result:
    def mappings(self):
        return self

    def all(self):
        return [{
            "sale_id": 25,
            "product_name": "Wireless Keyboard",
            "sale_source": "WhatsApp",
            "sale_price": Decimal("1200.00"),
            "sale_discount": Decimal("60.00"),
            "sale_paid": Decimal("1140.00"),
            "created_at": datetime(2026, 9, 5, 12, 30),
            "sale_status": "Confirmed",
            "payment_status": "Paid",
        }]


class YearlyResult:
    def __init__(self, rows):
        self.rows = rows

    def mappings(self):
        return self

    def all(self):
        return self.rows


class Connection:
    def __init__(self, result=None):
        self.statement = ""
        self.parameters = {}
        self.result = result or Result()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement, parameters):
        self.statement = str(statement)
        self.parameters = parameters
        return self.result


class Engine:
    def __init__(self, result=None):
        self.connection = Connection(result)

    def connect(self):
        return self.connection


def setup_function():
    main.app.dependency_overrides.clear()


def teardown_function():
    main.app.dependency_overrides.clear()


def test_monthly_sales_report_uses_existing_fields_and_bounds(monkeypatch):
    test_engine = Engine()
    monkeypatch.setattr(company_reports, "engine", test_engine)
    main.app.dependency_overrides[company_reports.admin_user] = lambda: ADMIN

    response = TestClient(main.app).get(
        "/admin/company-reports/monthly-sales?month=9&year=2026"
    )

    assert response.status_code == 200
    sale = response.json()["sales"][0]
    assert sale["sale_id"] == 25
    assert sale["product_name"] == "Wireless Keyboard"
    assert sale["sale_source"] == "WhatsApp"
    assert sale["sale_price"] == "1200.00"
    assert sale["sale_discount"] == "60.00"
    assert sale["sale_paid"] == "1140.00"
    assert sale["sale_status"] == "Confirmed"
    assert sale["payment_status"] == "Paid"
    assert test_engine.connection.parameters == {
        "start_date": datetime(2026, 9, 1),
        "end_date": datetime(2026, 10, 1),
        "standardized_start": 1788201000.0,
        "standardized_end": 1790793000.0,
    }
    assert "p.product_id = s.product_id" in test_engine.connection.statement
    assert "l.lead_id = s.lead_id" in test_engine.connection.statement
    assert "ms.market_source_id = l.market_source_id" in (
        test_engine.connection.statement
    )
    assert "s.created_at >= :start_date" in test_engine.connection.statement
    assert "s.created_at < :end_date" in test_engine.connection.statement


def test_monthly_sales_report_rejects_non_admin(monkeypatch):
    monkeypatch.setattr(company_reports, "engine", Engine())
    main.app.dependency_overrides[current_user] = lambda: SALES_PERSON

    response = TestClient(main.app).get(
        "/admin/company-reports/monthly-sales?month=9&year=2026"
    )

    assert response.status_code == 403


def test_yearly_sales_report_aggregates_existing_sales_and_payment_rules(monkeypatch):
    rows = []
    for month in range(1, 13):
        rows.append({
            "month_number": month,
            "sales_count": 0,
            "draft_sales": 0,
            "confirmed_sales": 0,
            "completed_sales": 0,
            "cancelled_sales": 0,
            "paid_sales": 0,
            "total_revenue": Decimal("0"),
            "paid_amount": Decimal("0"),
            "outstanding_amount": Decimal("0"),
        })
    rows[0].update({
        "sales_count": 2,
        "completed_sales": 1,
        "cancelled_sales": 1,
        "paid_sales": 1,
        "total_revenue": Decimal("200.00"),
        "paid_amount": Decimal("80.00"),
        "outstanding_amount": Decimal("120.00"),
    })
    rows[1].update({
        "sales_count": 1,
        "confirmed_sales": 1,
        "total_revenue": Decimal("200.00"),
        "outstanding_amount": Decimal("200.00"),
    })
    test_engine = Engine(YearlyResult(rows))
    monkeypatch.setattr(company_reports, "engine", test_engine)
    main.app.dependency_overrides[company_reports.admin_user] = lambda: ADMIN

    response = TestClient(main.app).get(
        "/admin/company-reports/yearly-sales?year=2026"
    )

    assert response.status_code == 200
    data = response.json()
    assert data["year"] == 2026
    assert data["summary"] == {
        "sales_count": 3,
        "draft_sales": 0,
        "confirmed_sales": 1,
        "completed_sales": 1,
        "cancelled_sales": 1,
        "paid_sales": 1,
        "total_revenue": "400.00",
        "paid_amount": "80.00",
        "outstanding_amount": "320.00",
    }
    assert len(data["monthly_breakdown"]) == 12
    assert data["monthly_breakdown"][0]["total_revenue"] == "200.00"
    assert data["monthly_breakdown"][1]["outstanding_amount"] == "200.00"
    assert "crm_timestamp_metadata" in test_engine.connection.statement
    assert "s.created_at >= :start_date" in test_engine.connection.statement
    assert "s.created_at < :end_date" in test_engine.connection.statement
    assert "sale_status = 3" in test_engine.connection.statement
    assert "sale_status = 4" in test_engine.connection.statement
    assert test_engine.connection.parameters == {
        "start_date": datetime(2026, 1, 1),
        "end_date": datetime(2027, 1, 1),
        "standardized_start_epoch": normalize_datetime_input(
            datetime(2026, 1, 1)
        ).timestamp(),
        "standardized_end_epoch": normalize_datetime_input(
            datetime(2027, 1, 1)
        ).timestamp(),
    }


def test_yearly_sales_report_rejects_non_admin(monkeypatch):
    monkeypatch.setattr(company_reports, "engine", Engine())
    main.app.dependency_overrides[current_user] = lambda: SALES_PERSON

    response = TestClient(main.app).get(
        "/admin/company-reports/yearly-sales?year=2026"
    )

    assert response.status_code == 403
