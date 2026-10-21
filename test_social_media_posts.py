from datetime import datetime
from importlib import import_module

from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

import backend.main as main
import backend.social_media_posts as social_posts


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
        return self.row


class SocialPostsConnection:
    def __init__(self):
        self.products = {1: "Toyota Fortuner 2022", 2: "Dining Table"}
        self.posts = {}
        self.next_id = 1

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement, parameters=None):
        sql = str(statement)
        values = parameters or {}
        if "SELECT product_id FROM public.products" in sql:
            product_id = values["product_id"]
            return Result(
                row={"product_id": product_id}
                if product_id in self.products else None
            )
        if "INSERT INTO public.social_media_posts" in sql:
            if values["product_id"] not in self.products:
                raise IntegrityError("insert", values, None, Exception("fk"))
            if any(
                post["platform"] == values["platform"]
                and post["external_post_id"] == values["external_post_id"]
                for post in self.posts.values()
            ):
                raise IntegrityError(
                    "insert", values, None, Exception("unique"))
            social_post_id = self.next_id
            self.next_id += 1
            now = datetime(2026, 10, 3, 12, 0)
            self.posts[social_post_id] = {
                "social_post_id": social_post_id,
                **values,
                "created_at": now,
                "updated_at": now,
            }
            return Result(row={"social_post_id": social_post_id})
        if "UPDATE public.social_media_posts" in sql:
            post = self.posts.get(values["social_post_id"])
            if post is None:
                return Result()
            if any(
                existing_id != values["social_post_id"]
                and existing["platform"] == values["platform"]
                and existing["external_post_id"] == values["external_post_id"]
                for existing_id, existing in self.posts.items()
            ):
                raise IntegrityError(
                    "update", values, None, Exception("unique"))
            post.update(values)
            post["updated_at"] = datetime(2026, 10, 3, 12, 30)
            return Result(row={"social_post_id": values["social_post_id"]})
        if "DELETE FROM public.social_media_posts" in sql:
            deleted = self.posts.pop(values["social_post_id"], None)
            return Result(
                row={"social_post_id": values["social_post_id"]}
                if deleted else None
            )
        if "FROM public.social_media_posts AS p" in sql:
            rows = [self._response(post) for post in self.posts.values()]
            if "WHERE p.social_post_id = :social_post_id" in sql:
                row = next((
                    item for item in rows
                    if item["social_post_id"] == values["social_post_id"]
                ), None)
                return Result(row=row)
            return Result(rows=list(reversed(rows)))
        raise AssertionError(f"Unexpected SQL: {sql}")

    def _response(self, post):
        return {
            **post,
            "product_name": self.products[post["product_id"]],
        }


class SocialPostsEngine:
    def __init__(self):
        self.connection = SocialPostsConnection()

    def connect(self):
        return self.connection

    def begin(self):
        return self.connection


def setup_function():
    main.app.dependency_overrides.clear()


def teardown_function():
    main.app.dependency_overrides.clear()


def _post_payload(**changes):
    return {
        "product_id": 1,
        "platform": "Instagram",
        "external_post_id": "IG4587",
        "post_title": "Fortuner for sale",
        "post_url": "https://example.test/post/IG4587",
        "status": 1,
        **changes,
    }


def test_admin_can_create_social_post_for_existing_product(monkeypatch):
    engine = SocialPostsEngine()
    monkeypatch.setattr(social_posts, "engine", engine)
    main.app.dependency_overrides[social_posts.admin_user] = lambda: ADMIN

    response = TestClient(main.app).post(
        "/admin/social-media-posts", json=_post_payload()
    )

    assert response.status_code == 201
    result = response.json()["social_media_post"]
    assert result["product_id"] == 1
    assert result["product_name"] == "Toyota Fortuner 2022"
    assert result["external_post_id"] == "IG4587"


def test_non_admin_cannot_create_social_post():
    response = TestClient(main.app).post(
        "/admin/social-media-posts", json=_post_payload()
    )

    assert response.status_code == 401


def test_nonexistent_product_is_rejected(monkeypatch):
    monkeypatch.setattr(social_posts, "engine", SocialPostsEngine())
    main.app.dependency_overrides[social_posts.admin_user] = lambda: ADMIN

    response = TestClient(main.app).post(
        "/admin/social-media-posts", json=_post_payload(product_id=404)
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "Invalid product_id"


def test_platform_and_status_are_validated(monkeypatch):
    monkeypatch.setattr(social_posts, "engine", SocialPostsEngine())
    main.app.dependency_overrides[social_posts.admin_user] = lambda: ADMIN
    client = TestClient(main.app)

    invalid_platform = client.post(
        "/admin/social-media-posts", json=_post_payload(platform="TikTok")
    )
    invalid_status = client.post(
        "/admin/social-media-posts", json=_post_payload(status=3)
    )

    assert invalid_platform.status_code == 422
    assert invalid_status.status_code == 422


def test_duplicate_platform_and_post_id_is_rejected(monkeypatch):
    monkeypatch.setattr(social_posts, "engine", SocialPostsEngine())
    main.app.dependency_overrides[social_posts.admin_user] = lambda: ADMIN
    client = TestClient(main.app)

    assert client.post("/admin/social-media-posts",
                       json=_post_payload()).status_code == 201
    duplicate = client.post(
        "/admin/social-media-posts", json=_post_payload(product_id=2)
    )

    assert duplicate.status_code == 409


def test_same_external_id_is_allowed_on_another_platform(monkeypatch):
    monkeypatch.setattr(social_posts, "engine", SocialPostsEngine())
    main.app.dependency_overrides[social_posts.admin_user] = lambda: ADMIN
    client = TestClient(main.app)

    first = client.post("/admin/social-media-posts", json=_post_payload())
    second = client.post(
        "/admin/social-media-posts",
        json=_post_payload(platform="Facebook"),
    )

    assert first.status_code == 201
    assert second.status_code == 201


def test_list_returns_product_name_and_update_delete_work(monkeypatch):
    monkeypatch.setattr(social_posts, "engine", SocialPostsEngine())
    main.app.dependency_overrides[social_posts.admin_user] = lambda: ADMIN
    client = TestClient(main.app)
    created = client.post("/admin/social-media-posts", json=_post_payload())
    post_id = created.json()["social_media_post"]["social_post_id"]

    listed = client.get("/admin/social-media-posts")
    updated = client.put(
        f"/admin/social-media-posts/{post_id}",
        json=_post_payload(product_id=2, platform="YouTube", status=2),
    )
    deleted = client.delete(f"/admin/social-media-posts/{post_id}")

    assert listed.status_code == 200
    assert listed.json()[
        "social_media_posts"][0]["product_name"] == "Toyota Fortuner 2022"
    assert updated.status_code == 200
    assert updated.json()[
        "social_media_post"]["product_name"] == "Dining Table"
    assert updated.json()["social_media_post"]["platform"] == "YouTube"
    assert deleted.status_code == 200
    assert client.get(
        f"/admin/social-media-posts/{post_id}").status_code == 404


def test_migration_preserves_existing_sales_product_relationship(monkeypatch):
    migration = import_module(
        "backend.alembic.versions.20261003_12_create_social_media_posts"
    )
    calls = []

    class Operations:
        def __getattr__(self, name):
            def record(*args, **kwargs):
                calls.append((name, args, kwargs))
            return record

    monkeypatch.setattr(migration, "op", Operations())
    migration.upgrade()

    created_table = next(call for call in calls if call[0] == "create_table")
    assert created_table[1][0] == "social_media_posts"
    assert not any(
        "sales" in repr(args).lower() or "sales" in repr(kwargs).lower()
        for _name, args, kwargs in calls
    )
    foreign_key = next(call for call in calls if call[0] == "create_table")
    assert any(
        getattr(item, "name", None) == "fk_social_media_posts_product"
        for item in foreign_key[1][1:]
    )
