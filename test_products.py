from datetime import datetime

from fastapi.testclient import TestClient
import requests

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
        self.product_exists = True
        self.existing_facebook_post = None
        self.existing_instagram_post = None
        self.instagram_account = None
        self.facebook_accounts = []
        self.social_post_insert = None
        self.social_post_update = None
        self.fail_social_post_insert = False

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
        if "FROM public.social_media_posts" in sql:
            if "platform = 'Instagram'" in sql:
                return Result(row=self.existing_instagram_post)
            return Result(row=self.existing_facebook_post)
        if "FROM public.social_accounts" in sql:
            if "platform = 'Facebook'" in sql:
                if parameters and "id" in parameters:
                    acc = next((a for a in self.facebook_accounts if a["social_account_id"] == parameters["id"]), None)
                    return Result(row=acc)
                if parameters and "page_id" in parameters:
                    acc = next((a for a in self.facebook_accounts if str(a.get("external_account_id")) == str(parameters["page_id"])), None)
                    return Result(row=acc)
                return Result(rows=self.facebook_accounts)
            return Result(row=self.instagram_account)
        if "UPDATE public.social_media_posts" in sql:
            self.social_post_update = parameters
            return Result(row={"social_post_id": parameters.get("social_post_id", 55)})
        if "INSERT INTO public.social_media_posts" in sql:
            if self.fail_social_post_insert:
                raise Exception("DB insert error")
            self.social_post_insert = parameters
            return Result(row={"social_post_id": 55})
        if "WHERE product_id = :product_id" in sql:
            return Result(row=self._product() if self.product_exists else None)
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
            "selling_price": "85000.00",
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


class MockResponse:
    def __init__(self, json_data, ok=True, status_code=200):
        self._json = json_data
        self.ok = ok
        self.status_code = status_code

    def json(self):
        return self._json


def test_publish_product_to_facebook_success(monkeypatch, tmp_path):
    engine = ProductsEngine()
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    image_file = tmp_path / "0123456789abcdef0123456789abcdef.png"
    image_file.write_bytes(b"\x89PNG\r\n\x1a\nfakeimage")

    monkeypatch.setenv("META_PAGE_ACCESS_TOKEN", "mock-token-xyz")
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")
    monkeypatch.setenv("META_PAGE_ID", "123456789")

    captured_request = {}

    def mock_post(url, data=None, files=None, timeout=None):
        captured_request["url"] = url
        captured_request["data"] = data
        captured_request["files"] = files
        captured_request["timeout"] = timeout
        return MockResponse({"id": "photo_1001", "post_id": "123456789_555"})

    monkeypatch.setattr(products.requests, "post", mock_post)

    client = TestClient(main.app)
    response = client.post("/admin/products/14/publish/facebook")

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["product_id"] == 14
    assert data["platform"] == "Facebook"
    assert data["external_post_id"] == "123456789_555"
    assert data["post_url"] == "https://www.facebook.com/123456789_555"
    assert data["social_post_id"] == 55

    assert captured_request["url"] == (
        "https://graph.facebook.com/v20.0/123456789/photos"
    )
    assert captured_request["data"]["access_token"] == "mock-token-xyz"
    assert "Desk Lamp" in captured_request["data"]["caption"]
    assert "Price: 85000.00" in captured_request["data"]["caption"]
    assert "Vehicle Code: LAMP-01" in captured_request["data"]["caption"]
    assert "source" in captured_request["files"]

    assert engine.connection.social_post_insert["product_id"] == 14
    assert (
        engine.connection.social_post_insert["external_post_id"]
        == "123456789_555"
    )
    assert (
        engine.connection.social_post_insert["post_url"]
        == "https://www.facebook.com/123456789_555"
    )


def test_publish_product_to_facebook_already_published(monkeypatch, tmp_path):
    engine = ProductsEngine()
    engine.connection.existing_facebook_post = {"social_post_id": 10}
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    monkeypatch.setenv("META_PAGE_ACCESS_TOKEN", "mock-token-xyz")
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")

    client = TestClient(main.app)
    response = client.post("/admin/products/14/publish/facebook")

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Vehicle advertisement is already published to Facebook"
    )


def test_publish_product_to_facebook_missing_token(monkeypatch, tmp_path):
    engine = ProductsEngine()
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    monkeypatch.delenv("META_PAGE_ACCESS_TOKEN", raising=False)
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")

    client = TestClient(main.app)
    response = client.post("/admin/products/14/publish/facebook")

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "Facebook Page access token is not configured"
    )


def test_publish_product_to_facebook_missing_image(monkeypatch, tmp_path):
    engine = ProductsEngine()
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    monkeypatch.setenv("META_PAGE_ACCESS_TOKEN", "mock-token-xyz")
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")

    client = TestClient(main.app)
    response = client.post("/admin/products/14/publish/facebook")

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "Vehicle image file not found on server"
    )


def test_publish_product_to_facebook_api_error(monkeypatch, tmp_path):
    engine = ProductsEngine()
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    image_file = tmp_path / "0123456789abcdef0123456789abcdef.png"
    image_file.write_bytes(b"\x89PNG\r\n\x1a\nfakeimage")

    monkeypatch.setenv("META_PAGE_ACCESS_TOKEN", "mock-token-xyz")
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")

    def mock_post(url, data=None, files=None, timeout=None):
        return MockResponse(
            {"error": {"message": "Invalid OAuth access token.", "code": 190}},
            ok=False,
            status_code=400,
        )

    monkeypatch.setattr(products.requests, "post", mock_post)

    client = TestClient(main.app)
    response = client.post("/admin/products/14/publish/facebook")

    assert response.status_code == 502
    assert "Facebook API error: Invalid OAuth access token." in (
        response.json()["detail"]
    )
    assert engine.connection.social_post_insert is None


def test_publish_product_to_facebook_network_error(monkeypatch, tmp_path):
    engine = ProductsEngine()
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    image_file = tmp_path / "0123456789abcdef0123456789abcdef.png"
    image_file.write_bytes(b"\x89PNG\r\n\x1a\nfakeimage")

    monkeypatch.setenv("META_PAGE_ACCESS_TOKEN", "mock-token-xyz")
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")

    def mock_post(url, data=None, files=None, timeout=None):
        raise requests.RequestException("Connection error")

    monkeypatch.setattr(products.requests, "post", mock_post)

    client = TestClient(main.app)
    response = client.post("/admin/products/14/publish/facebook")

    assert response.status_code == 502
    assert response.json()["detail"] == "Unable to contact Facebook Graph API"
    assert engine.connection.social_post_insert is None


def test_publish_product_to_facebook_not_found(monkeypatch, tmp_path):
    engine = ProductsEngine()
    engine.connection.product_exists = False
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    monkeypatch.setenv("META_PAGE_ACCESS_TOKEN", "mock-token-xyz")
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")

    client = TestClient(main.app)
    response = client.post("/admin/products/999/publish/facebook")

    assert response.status_code == 404
    assert response.json()["detail"] == "Product not found"


def test_publish_product_to_instagram_success(monkeypatch, tmp_path):
    engine = ProductsEngine()
    engine.connection.instagram_account = {
        "social_account_id": 1,
        "external_account_id": "17841400000000000",
        "username": "dealer_auto",
        "access_token_encrypted": "encrypted-token",
        "token_expires_at": datetime(2026, 12, 31, 12, 0),
        "granted_scopes": (
            "instagram_business_basic,"
            "instagram_business_manage_comments,"
            "instagram_business_content_publish"
        ),
    }
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    image_file = tmp_path / "0123456789abcdef0123456789abcdef.png"
    image_file.write_bytes(b"\x89PNG\r\n\x1a\nfakeimage")

    monkeypatch.setenv("PUBLIC_APP_URL", "https://crm.fyntric.com")
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")

    from backend import instagram_integration

    monkeypatch.setattr(
        instagram_integration,
        "_valid_token",
        lambda account: "valid-decrypted-ig-token",
    )

    captured_requests = []
    captured_get = []

    def mock_post(url, data=None, files=None, timeout=None):
        captured_requests.append({"url": url, "data": data})
        if "/media_publish" in url:
            return MockResponse({"id": "ig_media_999888"})
        return MockResponse({"id": "container_111222"})

    def mock_get(url, params=None, timeout=None):
        captured_get.append({"url": url, "params": params})
        return MockResponse({
            "id": "ig_media_999888",
            "permalink": "https://www.instagram.com/p/DB_mock_shortcode/",
        })

    monkeypatch.setattr(products.requests, "post", mock_post)
    monkeypatch.setattr(products.requests, "get", mock_get)

    client = TestClient(main.app)
    response = client.post("/admin/products/14/publish/instagram")

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["product_id"] == 14
    assert data["platform"] == "Instagram"
    assert data["external_post_id"] == "ig_media_999888"
    assert data["post_url"] == "https://www.instagram.com/p/DB_mock_shortcode/"
    assert data["social_post_id"] == 55

    assert len(captured_requests) == 2
    assert (
        captured_requests[0]["url"]
        == "https://graph.instagram.com/v20.0/17841400000000000/media"
    )
    assert (
        captured_requests[0]["data"]["image_url"]
        == "https://crm.fyntric.com/admin/products/images/0123456789abcdef0123456789abcdef.png"
    )
    assert "Desk Lamp" in captured_requests[0]["data"]["caption"]
    assert "Price: 85000.00" in captured_requests[0]["data"]["caption"]
    assert (
        captured_requests[0]["data"]["access_token"]
        == "valid-decrypted-ig-token"
    )

    assert (
        captured_requests[1]["url"]
        == "https://graph.instagram.com/v20.0/17841400000000000/media_publish"
    )
    assert captured_requests[1]["data"]["creation_id"] == "container_111222"
    assert (
        captured_requests[1]["data"]["access_token"]
        == "valid-decrypted-ig-token"
    )

    assert len(captured_get) == 1
    assert (
        captured_get[0]["url"]
        == "https://graph.instagram.com/v20.0/ig_media_999888"
    )
    assert captured_get[0]["params"] == {
        "fields": "permalink",
        "access_token": "valid-decrypted-ig-token",
    }

    assert engine.connection.social_post_insert["platform"] == "Instagram"
    assert (
        engine.connection.social_post_insert["external_post_id"]
        == "ig_media_999888"
    )
    assert (
        engine.connection.social_post_insert["post_url"]
        == "https://www.instagram.com/p/DB_mock_shortcode/"
    )


def test_publish_product_to_instagram_duplicate_rejected(
    monkeypatch, tmp_path
):
    engine = ProductsEngine()
    engine.connection.existing_instagram_post = {"social_post_id": 10}
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    client = TestClient(main.app)
    response = client.post("/admin/products/14/publish/instagram")

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Vehicle advertisement is already published to Instagram"
    )


def test_publish_product_to_instagram_missing_account(monkeypatch, tmp_path):
    engine = ProductsEngine()
    engine.connection.instagram_account = None
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    client = TestClient(main.app)
    response = client.post("/admin/products/14/publish/instagram")

    assert response.status_code == 503
    assert response.json()["detail"] == "No active Instagram account connected"


def test_publish_product_to_instagram_missing_permission(
    monkeypatch, tmp_path
):
    engine = ProductsEngine()
    engine.connection.instagram_account = {
        "social_account_id": 1,
        "external_account_id": "17841400000000000",
        "username": "dealer_auto",
        "access_token_encrypted": "encrypted-token",
        "token_expires_at": datetime(2026, 12, 31, 12, 0),
        "granted_scopes": "instagram_business_basic,instagram_business_manage_comments",
    }
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    client = TestClient(main.app)
    response = client.post("/admin/products/14/publish/instagram")

    assert response.status_code == 403
    assert "instagram_business_content_publish" in response.json()["detail"]


def test_publish_product_to_instagram_expired_token(monkeypatch, tmp_path):
    engine = ProductsEngine()
    engine.connection.instagram_account = {
        "social_account_id": 1,
        "external_account_id": "17841400000000000",
        "username": "dealer_auto",
        "access_token_encrypted": "encrypted-token",
        "token_expires_at": datetime(2026, 1, 1, 12, 0),
        "granted_scopes": "instagram_business_content_publish",
    }
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    from backend import instagram_integration

    def mock_invalid(account):
        raise RuntimeError("Reauthorization needed")

    monkeypatch.setattr(instagram_integration, "_valid_token", mock_invalid)

    client = TestClient(main.app)
    response = client.post("/admin/products/14/publish/instagram")

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Instagram connection needs to be reauthorized"
    )


def test_publish_product_to_instagram_inaccessible_image_url(
    monkeypatch, tmp_path
):
    engine = ProductsEngine()
    engine.connection.instagram_account = {
        "social_account_id": 1,
        "external_account_id": "17841400000000000",
        "username": "dealer_auto",
        "access_token_encrypted": "encrypted-token",
        "token_expires_at": datetime(2026, 12, 31, 12, 0),
        "granted_scopes": "instagram_business_content_publish",
    }
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    image_file = tmp_path / "0123456789abcdef0123456789abcdef.png"
    image_file.write_bytes(b"\x89PNG\r\n\x1a\nfakeimage")

    monkeypatch.delenv("PUBLIC_APP_URL", raising=False)
    monkeypatch.delenv("BACKEND_PUBLIC_URL", raising=False)
    monkeypatch.delenv("NEXT_PUBLIC_API_URL", raising=False)

    from backend import instagram_integration

    monkeypatch.setattr(
        instagram_integration, "_valid_token", lambda a: "valid-token"
    )

    client = TestClient(main.app)
    response = client.post("/admin/products/14/publish/instagram")

    assert response.status_code == 422
    assert "Instagram requires a publicly accessible HTTPS image URL" in (
        response.json()["detail"]
    )


def test_publish_product_to_instagram_container_api_error(
    monkeypatch, tmp_path
):
    engine = ProductsEngine()
    engine.connection.instagram_account = {
        "social_account_id": 1,
        "external_account_id": "17841400000000000",
        "username": "dealer_auto",
        "access_token_encrypted": "encrypted-token",
        "token_expires_at": datetime(2026, 12, 31, 12, 0),
        "granted_scopes": "instagram_business_content_publish",
    }
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    image_file = tmp_path / "0123456789abcdef0123456789abcdef.png"
    image_file.write_bytes(b"\x89PNG\r\n\x1a\nfakeimage")

    monkeypatch.setenv("PUBLIC_APP_URL", "https://crm.fyntric.com")
    from backend import instagram_integration

    monkeypatch.setattr(
        instagram_integration, "_valid_token", lambda a: "valid-token"
    )

    def mock_post_err(url, data=None, timeout=None):
        return MockResponse(
            {"error": {"message": "Invalid aspect ratio."}},
            ok=False,
            status_code=400,
        )

    monkeypatch.setattr(products.requests, "post", mock_post_err)

    client = TestClient(main.app)
    response = client.post("/admin/products/14/publish/instagram")

    assert response.status_code == 502
    assert "Instagram API error: Invalid aspect ratio." in (
        response.json()["detail"]
    )


def test_publish_product_to_instagram_publish_api_error(
    monkeypatch, tmp_path
):
    engine = ProductsEngine()
    engine.connection.instagram_account = {
        "social_account_id": 1,
        "external_account_id": "17841400000000000",
        "username": "dealer_auto",
        "access_token_encrypted": "encrypted-token",
        "token_expires_at": datetime(2026, 12, 31, 12, 0),
        "granted_scopes": "instagram_business_content_publish",
    }
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    image_file = tmp_path / "0123456789abcdef0123456789abcdef.png"
    image_file.write_bytes(b"\x89PNG\r\n\x1a\nfakeimage")

    monkeypatch.setenv("PUBLIC_APP_URL", "https://crm.fyntric.com")
    from backend import instagram_integration

    monkeypatch.setattr(
        instagram_integration, "_valid_token", lambda a: "valid-token"
    )

    def mock_post(url, data=None, timeout=None):
        if "/media_publish" in url:
            return MockResponse(
                {"error": {"message": "Media is not ready."}},
                ok=False,
                status_code=400,
            )
        return MockResponse({"id": "cont-123"})

    monkeypatch.setattr(products.requests, "post", mock_post)

    client = TestClient(main.app)
    response = client.post("/admin/products/14/publish/instagram")

    assert response.status_code == 502
    assert "Instagram API error: Media is not ready." in (
        response.json()["detail"]
    )


def test_publish_product_to_facebook_fallback_query_for_page_post_id(
    monkeypatch, tmp_path
):
    engine = ProductsEngine()
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    image_file = tmp_path / "0123456789abcdef0123456789abcdef.png"
    image_file.write_bytes(b"\x89PNG\r\n\x1a\nfakeimage")

    monkeypatch.setenv("META_PAGE_ACCESS_TOKEN", "mock-token-xyz")
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")
    monkeypatch.setenv("META_PAGE_ID", "123456789")

    captured_get = []

    def mock_post(url, data=None, files=None, timeout=None):
        return MockResponse({"id": "photo_1001"})

    def mock_get(url, params=None, timeout=None):
        captured_get.append({"url": url, "params": params})
        return MockResponse({
            "id": "photo_1001",
            "post_id": "123456789_page_post_888",
        })

    monkeypatch.setattr(products.requests, "post", mock_post)
    monkeypatch.setattr(products.requests, "get", mock_get)

    client = TestClient(main.app)
    response = client.post("/admin/products/14/publish/facebook")

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["external_post_id"] == "123456789_page_post_888"
    assert data["post_url"] == "https://www.facebook.com/123456789_page_post_888"
    assert (
        engine.connection.social_post_insert["external_post_id"]
        == "123456789_page_post_888"
    )
    assert len(captured_get) == 1
    assert captured_get[0]["url"] == "https://graph.facebook.com/v20.0/photo_1001"
    assert captured_get[0]["params"] == {
        "fields": "post_id",
        "access_token": "mock-token-xyz",
    }


def test_publish_product_to_facebook_missing_page_post_id_rejects_photo_id(
    monkeypatch, tmp_path
):
    engine = ProductsEngine()
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    image_file = tmp_path / "0123456789abcdef0123456789abcdef.png"
    image_file.write_bytes(b"\x89PNG\r\n\x1a\nfakeimage")

    monkeypatch.setenv("META_PAGE_ACCESS_TOKEN", "mock-token-xyz")
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")
    monkeypatch.setenv("META_PAGE_ID", "123456789")

    def mock_post(url, data=None, files=None, timeout=None):
        return MockResponse({"id": "photo_1001"})

    def mock_get(url, params=None, timeout=None):
        return MockResponse({"id": "photo_1001"})

    monkeypatch.setattr(products.requests, "post", mock_post)
    monkeypatch.setattr(products.requests, "get", mock_get)

    client = TestClient(main.app)
    response = client.post("/admin/products/14/publish/facebook")

    assert response.status_code == 502
    assert "Photo was published to Facebook (Photo ID: photo_1001), but Page post ID resolution failed." in response.json()["detail"]
    assert engine.connection.social_post_insert == {
        "product_id": 14,
        "external_post_id": "photo_1001",
        "post_title": "Desk Lamp",
        "social_account_id": None,
    }


def test_publish_product_to_facebook_retry_recovers_page_post_id(
    monkeypatch, tmp_path
):
    engine = ProductsEngine()
    engine.connection.existing_facebook_post = {
        "social_post_id": 77,
        "external_post_id": "photo_1001",
        "status": 2,
    }
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    monkeypatch.setenv("META_PAGE_ACCESS_TOKEN", "mock-token-xyz")
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")

    post_calls = []

    def mock_post(url, data=None, files=None, timeout=None):
        post_calls.append(url)
        return MockResponse({"id": "new_photo"})

    def mock_get(url, params=None, timeout=None):
        return MockResponse({
            "id": "photo_1001",
            "post_id": "123456789_recovered_999",
        })

    monkeypatch.setattr(products.requests, "post", mock_post)
    monkeypatch.setattr(products.requests, "get", mock_get)

    client = TestClient(main.app)
    response = client.post("/admin/products/14/publish/facebook")

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["external_post_id"] == "123456789_recovered_999"
    assert data["post_url"] == "https://www.facebook.com/123456789_recovered_999"
    assert len(post_calls) == 0
    assert engine.connection.social_post_update == {
        "social_post_id": 77,
        "external_post_id": "123456789_recovered_999",
        "post_url": "https://www.facebook.com/123456789_recovered_999",
        "social_account_id": None,
    }


def test_publish_product_to_facebook_requires_explicit_page_selection_when_pages_connected(
    monkeypatch, tmp_path
):
    import backend.token_encryption as token_encryption
    engine = ProductsEngine()
    enc1 = token_encryption.encrypt_facebook_token("token-auto-demo")
    enc2 = token_encryption.encrypt_facebook_token("token-other-biz")
    engine.connection.facebook_accounts = [
        {
            "social_account_id": 1,
            "platform": "Facebook",
            "external_account_id": "1340789112459315",
            "username": "Auto Demo Lab",
            "account_type": "Cars",
            "access_token_encrypted": enc1,
            "status": 1,
        },
        {
            "social_account_id": 3,
            "platform": "Facebook",
            "external_account_id": "669158946280716",
            "username": "Kitchen Accessories",
            "account_type": "Kitchen Supply Store",
            "access_token_encrypted": enc2,
            "status": 1,
        },
    ]
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    image_file = tmp_path / "0123456789abcdef0123456789abcdef.png"
    image_file.write_bytes(b"\x89PNG\r\n\x1a\nfakeimage")

    client = TestClient(main.app)

    # Calling without page selection must reject with HTTP 422
    resp_no_page = client.post("/admin/products/14/publish/facebook")
    assert resp_no_page.status_code == 422
    assert (
        resp_no_page.json()["detail"]
        == "Please select a connected Facebook Page to publish this vehicle advertisement."
    )

    # Calling with invalid page selection must reject with HTTP 404
    resp_bad_page = client.post(
        "/admin/products/14/publish/facebook",
        json={"social_account_id": 999},
    )
    assert resp_bad_page.status_code == 404
    assert (
        resp_bad_page.json()["detail"]
        == "Selected Facebook Page is not connected or inactive."
    )


def test_publish_product_to_facebook_explicit_page_selection_publishes_to_selected_page(
    monkeypatch, tmp_path
):
    import backend.token_encryption as token_encryption
    engine = ProductsEngine()
    enc1 = token_encryption.encrypt_facebook_token("token-auto-demo-xyz")
    enc2 = token_encryption.encrypt_facebook_token("token-kitchen-abc")
    engine.connection.facebook_accounts = [
        {
            "social_account_id": 1,
            "platform": "Facebook",
            "external_account_id": "1340789112459315",
            "username": "Auto Demo Lab",
            "account_type": "Cars",
            "access_token_encrypted": enc1,
            "status": 1,
        },
        {
            "social_account_id": 3,
            "platform": "Facebook",
            "external_account_id": "669158946280716",
            "username": "Kitchen Accessories",
            "account_type": "Kitchen Supply Store",
            "access_token_encrypted": enc2,
            "status": 1,
        },
    ]
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    image_file = tmp_path / "0123456789abcdef0123456789abcdef.png"
    image_file.write_bytes(b"\x89PNG\r\n\x1a\nfakeimage")

    captured_request = {}

    def mock_post(url, data=None, files=None, timeout=None):
        captured_request["url"] = url
        captured_request["data"] = data
        captured_request["files"] = files
        return MockResponse({"id": "photo_1001", "post_id": "1340789112459315_999"})

    monkeypatch.setattr(products.requests, "post", mock_post)

    client = TestClient(main.app)

    # Explicitly select "Auto Demo Lab" (social_account_id=1)
    response = client.post(
        "/admin/products/14/publish/facebook",
        json={"social_account_id": 1},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["social_account_id"] == 1
    assert data["page_id"] == "1340789112459315"
    assert data["external_post_id"] == "1340789112459315_999"

    # Verify Graph API was posted strictly to Auto Demo Lab
    assert (
        captured_request["url"]
        == "https://graph.facebook.com/v20.0/1340789112459315/photos"
    )
    assert captured_request["data"]["access_token"] == "token-auto-demo-xyz"

    # Verify database insert mapping contains the selected social_account_id
    assert engine.connection.social_post_insert["social_account_id"] == 1
    assert (
        engine.connection.social_post_insert["external_post_id"]
        == "1340789112459315_999"
    )


def test_publish_product_to_facebook_database_mapping_failure(
    monkeypatch, tmp_path
):
    engine = ProductsEngine()
    engine.connection.fail_social_post_insert = True
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    image_file = tmp_path / "0123456789abcdef0123456789abcdef.png"
    image_file.write_bytes(b"\x89PNG\r\n\x1a\nfakeimage")

    monkeypatch.setenv("META_PAGE_ACCESS_TOKEN", "mock-token-xyz")
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v20.0")

    def mock_post(url, data=None, files=None, timeout=None):
        return MockResponse({"id": "photo_1001", "post_id": "123456_555"})

    monkeypatch.setattr(products.requests, "post", mock_post)

    client = TestClient(main.app)
    response = client.post("/admin/products/14/publish/facebook")

    assert response.status_code == 500
    assert "Vehicle was published to Facebook (Post ID: 123456_555), but saving CRM post mapping failed" in (
        response.json()["detail"]
    )


def test_publish_product_to_instagram_permalink_failure_preserves_mapping(
    monkeypatch, tmp_path
):
    engine = ProductsEngine()
    engine.connection.instagram_account = {
        "social_account_id": 1,
        "external_account_id": "17841400000000000",
        "username": "dealer_auto",
        "access_token_encrypted": "encrypted-token",
        "token_expires_at": datetime(2026, 12, 31, 12, 0),
        "granted_scopes": "instagram_business_content_publish",
    }
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    image_file = tmp_path / "0123456789abcdef0123456789abcdef.png"
    image_file.write_bytes(b"\x89PNG\r\n\x1a\nfakeimage")

    monkeypatch.setenv("PUBLIC_APP_URL", "https://crm.fyntric.com")
    from backend import instagram_integration

    monkeypatch.setattr(
        instagram_integration, "_valid_token", lambda a: "valid-token"
    )

    def mock_post(url, data=None, timeout=None):
        if "/media_publish" in url:
            return MockResponse({"id": "ig_media_999888"})
        return MockResponse({"id": "cont-123"})

    def mock_get(url, params=None, timeout=None):
        return MockResponse(
            {"error": {"message": "Rate limit exceeded"}},
            ok=False,
            status_code=400,
        )

    monkeypatch.setattr(products.requests, "post", mock_post)
    monkeypatch.setattr(products.requests, "get", mock_get)

    client = TestClient(main.app)
    response = client.post("/admin/products/14/publish/instagram")

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["external_post_id"] == "ig_media_999888"
    assert data["post_url"] is None
    assert engine.connection.social_post_insert["external_post_id"] == "ig_media_999888"
    assert engine.connection.social_post_insert["post_url"] is None
    assert engine.connection.social_post_insert["platform"] == "Instagram"


def test_publish_product_to_instagram_database_mapping_failure(
    monkeypatch, tmp_path
):
    engine = ProductsEngine()
    engine.connection.fail_social_post_insert = True
    engine.connection.instagram_account = {
        "social_account_id": 1,
        "external_account_id": "17841400000000000",
        "username": "dealer_auto",
        "access_token_encrypted": "encrypted-token",
        "token_expires_at": datetime(2026, 12, 31, 12, 0),
        "granted_scopes": "instagram_business_content_publish",
    }
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    image_file = tmp_path / "0123456789abcdef0123456789abcdef.png"
    image_file.write_bytes(b"\x89PNG\r\n\x1a\nfakeimage")

    monkeypatch.setenv("PUBLIC_APP_URL", "https://crm.fyntric.com")
    from backend import instagram_integration

    monkeypatch.setattr(
        instagram_integration, "_valid_token", lambda a: "valid-token"
    )

    def mock_post(url, data=None, timeout=None):
        if "/media_publish" in url:
            return MockResponse({"id": "ig_media_999888"})
        return MockResponse({"id": "cont-123"})

    def mock_get(url, params=None, timeout=None):
        return MockResponse({
            "id": "ig_media_999888",
            "permalink": "https://www.instagram.com/p/DB_shortcode/",
        })

    monkeypatch.setattr(products.requests, "post", mock_post)
    monkeypatch.setattr(products.requests, "get", mock_get)

    client = TestClient(main.app)
    response = client.post("/admin/products/14/publish/instagram")

    assert response.status_code == 500
    assert "Vehicle was published to Instagram (Media ID: ig_media_999888), but saving CRM post mapping failed" in (
        response.json()["detail"]
    )


def test_publish_product_to_instagram_rejects_localhost_https(
    monkeypatch, tmp_path
):
    engine = ProductsEngine()
    engine.connection.instagram_account = {
        "social_account_id": 1,
        "external_account_id": "17841400000000000",
        "username": "dealer_auto",
        "access_token_encrypted": "encrypted-token",
        "token_expires_at": datetime(2026, 12, 31, 12, 0),
        "granted_scopes": "instagram_business_content_publish",
    }
    monkeypatch.setattr(products, "engine", engine)
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    main.app.dependency_overrides[products.admin_user] = lambda: ADMIN

    image_file = tmp_path / "0123456789abcdef0123456789abcdef.png"
    image_file.write_bytes(b"\x89PNG\r\n\x1a\nfakeimage")

    monkeypatch.setenv("PUBLIC_APP_URL", "https://localhost:8000")
    from backend import instagram_integration

    monkeypatch.setattr(
        instagram_integration, "_valid_token", lambda a: "valid-token"
    )

    client = TestClient(main.app)
    response = client.post("/admin/products/14/publish/instagram")

    assert response.status_code == 422
    assert "Instagram requires a publicly accessible HTTPS image URL" in (
        response.json()["detail"]
    )
    assert engine.connection.social_post_insert is None


def test_product_image_endpoint_is_public_without_admin_token(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(products, "PRODUCTS_UPLOAD_DIR", tmp_path)
    image_file = tmp_path / "0123456789abcdef0123456789abcdef.png"
    png_data = b"\x89PNG\r\n\x1a\nfake-public-image"
    image_file.write_bytes(png_data)

    client = TestClient(main.app)
    response = client.get(
        "/admin/products/images/0123456789abcdef0123456789abcdef.png"
    )

    assert response.status_code == 200
    assert response.content == png_data
