from datetime import datetime
from decimal import Decimal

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


class SalesConnection:
    def __init__(self):
        self.created_values = None
        self.list_sql = None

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
        },
    )

    assert response.status_code == 201
    values = test_engine.connection.created_values
    assert values["created_by"] == ADMIN["user_id"]
    assert values["product_id"] == 14
    assert values["invoice_id"].startswith("INV-")
    assert len(values["invoice_id"]) == 36
    assert response.json()["invoice_id"] == values["invoice_id"]
