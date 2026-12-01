from datetime import datetime, timezone
from decimal import Decimal
import re

from fastapi.testclient import TestClient

import backend.main as main
import backend.sales as sales


ADMIN = {
    "user_id": 5,
    "first_name": "Admin",
    "last_name": "User",
    "email": "admin@example.com",
    "phone": None,
    "user_type_id": 1,
    "status": 1,
}


class Result:
    def __init__(self, rows=None, row=None):
        self.rows = rows or []
        self.row = row

    def mappings(self):
        return self

    def all(self):
        return self.rows

    def first(self):
        return self.row or (self.rows[0] if self.rows else None)

    def one(self):
        if self.row is None:
            raise AssertionError("Expected one result row")
        return self.row


class SalesConnection:
    def __init__(self):
        self.created_values = None
        self.updated_values = None
        self.updated_sql = None
        self.updated_created_at = datetime(2026, 9, 28, 10, 0)
        self.list_sql = None
        self.pipeline_sql = None
        self.pipeline_parameters = None

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement, parameters=None):
        sql = str(statement)
        if "INSERT INTO public.sales" in sql:
            self.created_values = parameters
            return Result(row={
                "sale_id": 25,
                "invoice_id": parameters["invoice_id"],
                "created_at": parameters["created_at"],
            })
        if "UPDATE public.sales" in sql:
            self.updated_sql = sql
            self.updated_values = parameters
            if parameters["sale_id"] != 25:
                return Result()
            self.updated_created_at = parameters.get(
                "created_at",
                self.updated_created_at,
            )
            return Result(row={
                "sale_id": 25,
                "created_at": self.updated_created_at,
            })
        if "/* sales_pipeline */" in sql:
            self.pipeline_sql = sql
            self.pipeline_parameters = parameters
            return Result(row={
                "total_leads": 31,
                "draft_sales": 3,
                "confirmed_sales": 4,
                "completed_sales": 5,
                "cancelled_sales": 2,
            })
        if "FROM public.sales AS s" in sql:
            self.list_sql = sql
            return Result(rows=[{
                "sale_id": 25,
                "product_id": 14,
                "product_name": "Desk Lamp",
                "cost_price": Decimal("42.50"),
                "lead_id": 31,
                "invoice_id": "INV-EXISTING",
                "sale_price": Decimal("125.00"),
                "sale_paid": Decimal("25.00"),
                "sale_due": Decimal("100.00"),
                "sale_tax": Decimal("5.00"),
                "sale_discount": Decimal("0.00"),
                "sale_status": 1,
                "payment_status": 2,
                "payment_method": "Card",
                "description": "Initial payment",
                "created_at": datetime(2026, 9, 28, 10, 0),
                "created_by": "Admin User",
            }])
        if "FROM public.products" in sql:
            return Result(rows=[{"id": 14, "label": "Desk Lamp"}])
        if "FROM public.leads" in sql:
            return Result(rows=[{"id": 31, "company": "Acme", "name": "Sam"}])
        if "FROM public.sale_status" in sql:
            return Result(rows=[{"id": 1, "label": "draft"}])
        if "FROM public.payment_status" in sql:
            return Result(rows=[{"id": 2, "label": "partial"}])
        raise AssertionError(f"Unexpected query: {sql}")


class SalesEngine:
    def __init__(self):
        self.connection = SalesConnection()

    def connect(self):
        return self.connection

    def begin(self):
        return self.connection


def setup_function():
    main.app.dependency_overrides.clear()


def teardown_function():
    main.app.dependency_overrides.clear()


def test_sales_options_are_loaded_from_database(monkeypatch):
    monkeypatch.setattr(sales, "engine", SalesEngine())
    main.app.dependency_overrides[sales.admin_user] = lambda: ADMIN

    response = TestClient(main.app).get("/admin/sales/options")

    assert response.status_code == 200
    assert response.json()["products"] == [{"id": 14, "label": "Desk Lamp"}]
    assert response.json()["leads"][0]["id"] == 31
    assert response.json()["sale_statuses"][0]["id"] == 1
    assert response.json()["payment_statuses"][0]["id"] == 2


def test_sales_list_returns_database_rows(monkeypatch):
    test_engine: SalesEngine = SalesEngine()
    monkeypatch.setattr(sales, "engine", test_engine)
    main.app.dependency_overrides[sales.admin_user] = lambda: ADMIN

    response = TestClient(main.app).get("/admin/sales")

    assert response.status_code == 200
    result = response.json()["sales"][0]
    assert result["sale_id"] == 25
    assert result["product_id"] == "14"
    assert result["product_name"] == "Desk Lamp"
    assert result["cost_price"] == "42.50"
    assert result["sale_price"] == "125.00"
    assert result["created_by"] == "Admin User"
    assert "LEFT JOIN public.products AS p ON p.product_id = s.product_id" in (
        test_engine.connection.list_sql
    )


def test_sales_pipeline_counts_leads_and_sales_by_status(monkeypatch):
    test_engine = SalesEngine()
    monkeypatch.setattr(sales, "engine", test_engine)
    main.app.dependency_overrides[sales.admin_user] = lambda: ADMIN

    response = TestClient(main.app).get("/admin/sales/pipeline")

    assert response.status_code == 200
    assert response.json() == {
        "total_leads": 31,
        "draft_sales": 3,
        "confirmed_sales": 4,
        "completed_sales": 5,
        "cancelled_sales": 2,
    }
    query = re.sub(r"\s+", " ", test_engine.connection.pipeline_sql)
    assert "COUNT(DISTINCT l.lead_id)" in query
    assert "FROM public.sales AS s" in query
    assert "GROUP BY status.id" in query
    assert "JOIN public.sale_status AS status" in query
    assert "FILTER (WHERE sales_by_status.sale_status_id = 1)" in query
    assert "FILTER (WHERE sales_by_status.sale_status_id = 2)" in query
    assert "FILTER (WHERE sales_by_status.sale_status_id = 3)" in query
    assert "FILTER (WHERE sales_by_status.sale_status_id = 4)" in query
    assert "COUNT(DISTINCT l.lead_id)" in query
    assert test_engine.connection.pipeline_parameters == {}


def test_sales_pipeline_helper_applies_bounds_to_leads_and_sales():
    test_engine = SalesEngine()
    start_date = datetime(2026, 9, 1)
    end_date = datetime(2026, 10, 1)

    with test_engine.connect() as connection:
        result = sales.get_sales_pipeline(
            connection,
            start_date=start_date,
            end_date=end_date,
        )

    assert result == {
        "total_leads": 31,
        "draft_sales": 3,
        "confirmed_sales": 4,
        "completed_sales": 5,
        "cancelled_sales": 2,
    }
    query = re.sub(r"\s+", " ", test_engine.connection.pipeline_sql)
    assert "l.created_at >= :start_date" in query
    assert "l.created_at < :end_date" in query
    assert "s.created_at >= :start_date" in query
    assert "s.created_at < :end_date" in query
    assert test_engine.connection.pipeline_parameters == {
        "start_date": start_date,
        "end_date": end_date,
        "standardized_start_epoch": 1788201000.0,
        "standardized_end_epoch": 1790793000.0,
    }


def test_sales_pipeline_start_only_uses_marker_aware_ist_bound():
    test_engine = SalesEngine()
    start_date = datetime(2026, 9, 1)

    with test_engine.connect() as connection:
        sales.get_sales_pipeline(connection, start_date=start_date)

    query = re.sub(r"\s+", " ", test_engine.connection.pipeline_sql)
    parameters = test_engine.connection.pipeline_parameters
    assert "EXTRACT(EPOCH FROM s.created_at) >= :standardized_start_epoch" in query
    assert "EXTRACT(EPOCH FROM l.created_at) >= :standardized_start_epoch" in query
    assert "s.created_at >= :start_date" in query
    assert "l.created_at >= :start_date" in query
    assert parameters == {
        "start_date": start_date,
        "standardized_start_epoch": datetime(
            2026, 8, 31, 18, 30, tzinfo=timezone.utc
        ).timestamp(),
    }


def test_sales_pipeline_end_only_uses_marker_aware_ist_bound():
    test_engine = SalesEngine()
    end_date = datetime(2026, 10, 1)

    with test_engine.connect() as connection:
        sales.get_sales_pipeline(connection, end_date=end_date)

    query = re.sub(r"\s+", " ", test_engine.connection.pipeline_sql)
    parameters = test_engine.connection.pipeline_parameters
    assert "EXTRACT(EPOCH FROM s.created_at) < :standardized_end_epoch" in query
    assert "EXTRACT(EPOCH FROM l.created_at) < :standardized_end_epoch" in query
    assert "s.created_at < :end_date" in query
    assert "l.created_at < :end_date" in query
    assert parameters == {
        "end_date": end_date,
        "standardized_end_epoch": datetime(
            2026, 9, 30, 18, 30, tzinfo=timezone.utc
        ).timestamp(),
    }


def test_create_sale_generates_invoice_and_saves_admin_id(monkeypatch):
    test_engine: SalesEngine = SalesEngine()
    monkeypatch.setattr(sales, "engine", test_engine)
    main.app.dependency_overrides[sales.admin_user] = lambda: ADMIN

    response = TestClient(main.app).post(
        "/admin/sales",
        json={
            "product_id": 14,
            "lead_id": 31,
            "sale_price": "125.00",
            "sale_paid": "25.00",
            "sale_due": "100.00",
            "sale_tax": "5.00",
            "sale_discount": "0.00",
            "sale_status": 1,
            "payment_status": 2,
            "payment_method": "Card",
            "description": "Initial payment",
            "created_at": "2026-11-30T17:30:00",
        },
    )

    assert response.status_code == 201
    values = test_engine.connection.created_values
    assert values["created_by"] == ADMIN["user_id"]
    assert values["product_id"] == 14
    assert values["created_at"] == datetime(2026, 11, 30, 12, 0)
    assert values["invoice_id"].startswith("INV-")
    assert len(values["invoice_id"]) == 36
    assert response.json()["invoice_id"] == values["invoice_id"]
    assert response.json()["created_at"] == "2026-11-30T12:00:00"
    assert response.json()["timestamp_metadata"] == {"created_at": "utc-v1"}


def test_create_sale_accepts_a_past_sale_datetime(monkeypatch):
    test_engine = SalesEngine()
    monkeypatch.setattr(sales, "engine", test_engine)
    main.app.dependency_overrides[sales.admin_user] = lambda: ADMIN

    response = TestClient(main.app).post(
        "/admin/sales",
        json={
            "product_id": 14,
            "lead_id": 31,
            "sale_price": "125.00",
            "sale_status": 1,
            "payment_status": 2,
            "created_at": "2026-11-28T15:45:00+05:30",
        },
    )

    assert response.status_code == 201
    assert test_engine.connection.created_values["created_at"] == datetime(
        2026, 11, 28, 10, 15
    )


def test_update_sale_converts_changed_ist_datetime(monkeypatch):
    test_engine = SalesEngine()
    monkeypatch.setattr(sales, "engine", test_engine)
    monkeypatch.setattr(
        sales,
        "attach_timestamp_metadata",
        lambda _connection, _entity, rows, _id_field: [
            {**rows[0], "timestamp_metadata": {"created_at": "utc-v1"}}
        ],
    )
    main.app.dependency_overrides[sales.admin_user] = lambda: ADMIN

    response = TestClient(main.app).patch(
        "/admin/sales/25",
        json={"created_at": "2026-11-16T17:30:00+05:30"},
    )

    assert response.status_code == 200
    assert test_engine.connection.updated_values["created_at"] == datetime(
        2026, 11, 16, 12, 0
    )
    assert "created_at = :created_at" in test_engine.connection.updated_sql
    assert response.json() == {
        "sale_id": 25,
        "created_at": "2026-11-16T12:00:00",
        "timestamp_metadata": {"created_at": "utc-v1"},
    }


def test_update_sale_without_datetime_preserves_legacy_timestamp(monkeypatch):
    test_engine = SalesEngine()
    monkeypatch.setattr(sales, "engine", test_engine)
    main.app.dependency_overrides[sales.admin_user] = lambda: ADMIN

    response = TestClient(main.app).patch(
        "/admin/sales/25",
        json={"description": "Updated description"},
    )

    assert response.status_code == 200
    assert test_engine.connection.updated_values == {
        "description": "Updated description",
        "sale_id": 25,
    }
    update_clause = test_engine.connection.updated_sql.split("WHERE", 1)[0]
    assert "created_at =" not in update_clause
    assert response.json() == {
        "sale_id": 25,
        "created_at": "2026-09-28T10:00:00",
        "timestamp_metadata": {},
    }


def test_update_sale_rejects_missing_sale(monkeypatch):
    test_engine = SalesEngine()
    monkeypatch.setattr(sales, "engine", test_engine)
    main.app.dependency_overrides[sales.admin_user] = lambda: ADMIN

    response = TestClient(main.app).patch(
        "/admin/sales/26",
        json={"description": "Updated description"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Sale not found"
