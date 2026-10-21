from datetime import datetime

from fastapi.testclient import TestClient

import backend.main as main
import backend.products as products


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


class ProductsConnection:
    def __init__(self):
        self.created_values = None
        self.updated_values = None
        self.deleted_id = None
        self.categories = {
            7: {"category_id": 7, "title": "Vehicle", "status": 1},
            9: {"category_id": 9, "title": "Inactive", "status": 2},
        }
        self.product_category_id = 7

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement, parameters=None):
        sql = str(statement)
        if "SELECT category_id, title FROM public.product_categories" in sql:
            return Result(rows=[
                {"category_id": category["category_id"],
                    "title": category["title"]}
                for category in self.categories.values()
                if category["status"] == 1
            ])
        if "SELECT category_id FROM public.product_categories" in sql:
            return Result(
                row={"category_id": parameters["category_id"]}
                if parameters["category_id"] in self.categories else None
            )
        if "UPDATE public.products" in sql:
            self.updated_values = parameters
            return Result(row={
                **self._product(),
                **parameters,
                "category_id": parameters.get("category_id"),
            })
        if "DELETE FROM public.products" in sql:
            self.deleted_id = parameters["product_id"]
            return Result(row={"product_id": self.deleted_id})
        if "SELECT image_path, category_id FROM public.products" in sql:
            return Result(row={"image_path": self._product()["image_path"]})
        if "WHERE product_id = :product_id" in sql:
            return Result(row=self._product())
        if "INSERT INTO public.products" in sql:
            self.created_values = parameters
            return Result(row={
                "product_id": 14,
                "product_name": parameters["product_name"],
                "product_code": parameters["product_code"],
                "product_description": parameters["product_description"],
                "image_path": parameters["image_path"],
                "cost_price": parameters["cost_price"],
                "tax_percentage": parameters["tax_percentage"],
                "discount_percentage": parameters["discount_percentage"],
                "status": parameters["status"],
                "category_id": parameters["category_id"],
                "category_title": (
                    self.categories.get(
                        parameters["category_id"], {}).get("title")
                ),
                "created_at": datetime(2026, 9, 26, 10, 0),
                "updated_at": datetime(2026, 9, 26, 10, 0),
            })
        return Result(rows=[self._product()])

    def _product(self):
        category = self.categories.get(self.product_category_id)
        return {
            "product_id": 14,
            "product_name": "Desk Lamp",
            "product_code": "LAMP-01",
            "product_description": "Metal desk lamp",
            "image_path": (
                "/admin/products/images/"
                "0123456789abcdef0123456789abcdef.png"
            ),
            "cost_price": "42.50",
            "tax_percentage": "8",
            "discount_percentage": "0",
            "status": 1,
            "category_id": self.product_category_id,
            "category_title": category["title"] if category else None,
            "created_at": datetime(2026, 9, 26, 10, 0),
            "updated_at": datetime(2026, 9, 26, 10, 0),
        }


class ProductsEngine:
    def __init__(self):
        self.connection = ProductsConnection()

    def connect(self):
        return self.connection

    def begin(self):
        return self.connection


def setup_function():
    main.app.dependency_overrides.clear()


def teardown_function():
    main.app.dependency_overrides.clear()


def test_products_list_returns_database_rows(monkeypatch):
    monkeypatch.setattr(products, "engine", ProductsEngine())
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    response = TestClient(main.app).get("/admin/products")

    assert response.status_code == 200
    assert response.json()["products"][0]["product_name"] == "Desk Lamp"
    assert response.json()["products"][0]["category_title"] == "Vehicle"


def test_products_get_uses_requested_product_id(monkeypatch):
    engine = ProductsEngine()
    monkeypatch.setattr(products, "engine", engine)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    response = TestClient(main.app).get("/admin/products/14")

    assert response.status_code == 200
    assert response.json()["product"]["product_id"] == 14
    assert response.json()["product"]["category_title"] == "Vehicle"


def test_products_update_changes_requested_product(monkeypatch):
    engine = ProductsEngine()
    monkeypatch.setattr(products, "engine", engine)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    response = TestClient(main.app).put(
        "/admin/products/14",
        data={
            "product_name": "Updated Lamp",
            "product_code": "LAMP-02",
            "status": "2",
        },
    )

    assert response.status_code == 200
    assert engine.connection.updated_values["product_id"] == 14
    assert engine.connection.updated_values["product_name"] == "Updated Lamp"
    assert engine.connection.updated_values["image_path"].startswith(
        "/admin/products/images/"
    )


def test_products_delete_uses_requested_product_id(monkeypatch):
    engine = ProductsEngine()
    monkeypatch.setattr(products, "engine", engine)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    response = TestClient(main.app).delete("/admin/products/14")

    assert response.status_code == 200
    assert engine.connection.deleted_id == 14


def test_products_create_uploads_image_and_uses_admin_audit_ids(
    monkeypatch, tmp_path,
):
    engine = ProductsEngine()
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN
    png_header = b"\x89PNG\r\n\x1a\n"

    response = TestClient(main.app).post(
        "/admin/products",
        data={
            "product_name": "Desk Lamp",
            "product_description": "Metal desk lamp",
            "product_code": "LAMP-01",
            "cost_price": "42.50",
            "tax_percentage": "8",
            "discount_percentage": "0",
            "status": "1",
        },
        files={"image": ("lamp.png", png_header, "image/png")},
    )

    assert response.status_code == 201
    result = response.json()["product"]
    values = engine.connection.created_values
    assert result["product_name"] == "Desk Lamp"
    assert values["admin_id"] == ADMIN["user_id"]
    assert values["image_path"].startswith("/admin/products/images/")
    assert values["cost_price"] == "42.50"
    assert "created_at" not in values
    assert "updated_at" not in values
    uploaded_image = next(tmp_path.iterdir())
    assert len(list(tmp_path.iterdir())) == 1
    assert uploaded_image.read_bytes() == png_header
    image_response = TestClient(main.app).get(values["image_path"])
    assert image_response.status_code == 200
    assert image_response.content == png_header


def test_products_requires_admin_authentication():
    client = TestClient(main.app)

    assert client.get("/admin/products").status_code == 401
    assert client.post("/admin/products").status_code == 401
    assert client.get("/admin/product-categories").status_code == 401


def test_product_categories_options_return_only_active_categories(monkeypatch):
    monkeypatch.setattr(products, "engine", ProductsEngine())
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    response = TestClient(main.app).get("/admin/product-categories")

    assert response.status_code == 200
    assert response.json()["categories"] == [
        {"category_id": 7, "title": "Vehicle"},
    ]


def test_product_create_accepts_and_saves_category_id(
    monkeypatch, tmp_path,
):
    engine = ProductsEngine()
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    response = TestClient(main.app).post(
        "/admin/products",
        data={"product_name": "SUV", "category_id": "7"},
        files={"image": ("vehicle.png", b"\x89PNG\r\n\x1a\n", "image/png")},
    )

    assert response.status_code == 201
    assert engine.connection.created_values["category_id"] == 7
    assert response.json()["product"]["category_id"] == 7


def test_product_update_can_change_category(monkeypatch):
    engine = ProductsEngine()
    monkeypatch.setattr(products, "engine", engine)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    response = TestClient(main.app).put(
        "/admin/products/14",
        data={
            "product_name": "Updated Lamp",
            "category_id": "9",
        },
    )

    assert response.status_code == 200
    assert engine.connection.updated_values["category_id"] == 9


def test_product_update_can_keep_null_category(monkeypatch):
    engine = ProductsEngine()
    engine.connection.product_category_id = None
    monkeypatch.setattr(products, "engine", engine)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    response = TestClient(main.app).put(
        "/admin/products/14",
        data={"product_name": "Updated Lamp", "category_id": ""},
    )

    assert response.status_code == 200
    assert engine.connection.updated_values["category_id"] is None


def test_product_rejects_nonexistent_category(monkeypatch, tmp_path):
    engine = ProductsEngine()
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    response = TestClient(main.app).post(
        "/admin/products",
        data={"product_name": "SUV", "category_id": "404"},
        files={"image": ("vehicle.png", b"\x89PNG\r\n\x1a\n", "image/png")},
    )

    assert response.status_code == 422
    assert list(tmp_path.iterdir()) == []


def test_product_category_migration_restricts_category_deletion(monkeypatch):
    from importlib import import_module

    migration = import_module(
        "backend.alembic.versions.20261003_11_add_product_categories"
    )
    calls = []

    class Operations:
        def __getattr__(self, name):
            def record(*args, **kwargs):
                calls.append((name, args, kwargs))
            return record

    monkeypatch.setattr(migration, "op", Operations())
    migration.upgrade()

    foreign_key = next(
        call for call in calls if call[0] == "create_foreign_key")
    assert foreign_key[1][0] == "fk_products_category"
    assert foreign_key[1][1:5] == (
        "products", "product_categories", ["category_id"], ["category_id"]
    )
    assert foreign_key[2]["ondelete"] == "RESTRICT"
    assert foreign_key[2]["onupdate"] == "NO ACTION"
