"""Administrator CRUD routes for Product-linked social media posts."""

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from backend.auth import admin_user
from backend.date_time import (
    attach_timestamp_metadata,
    opt_in_utc_timestamp_metadata,
)
from backend.database import engine


router = APIRouter(
    prefix="/admin/social-media-posts", tags=["social-media-posts"])
Platform = Literal["Instagram", "Facebook", "YouTube"]


class SocialMediaPostInput(BaseModel):
    product_id: int = Field(gt=0)
    platform: Platform
    external_post_id: str = Field(min_length=1, max_length=255)
    post_title: str | None = Field(default=None, max_length=255)
    post_url: str | None = None
    status: int = Field(default=1, ge=1, le=2)


def _validate_product(product_id: int) -> None:
    with engine.connect() as connection:
        product = connection.execute(
            text(
                "SELECT product_id FROM public.products "
                "WHERE product_id = :product_id"
            ),
            {"product_id": product_id},
        ).first()
    if product is None:
        raise HTTPException(status_code=422, detail="Invalid product_id")


def _post_query(where_clause: str = "") -> str:
    return (
        "SELECT p.social_post_id, p.product_id, pr.product_name, p.platform, "
        "p.external_post_id, p.post_title, p.post_url, p.status, "
        "p.created_at, p.updated_at "
        "FROM public.social_media_posts AS p "
        "JOIN public.products AS pr ON pr.product_id = p.product_id "
        f"{where_clause}"
    )


@router.get("")
def list_social_media_posts(
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, list[dict[str, Any]]]:
    statement = text(
        _post_query("ORDER BY p.social_post_id DESC")
    )
    with engine.connect() as connection:
        rows = connection.execute(statement).mappings().all()
        rows = attach_timestamp_metadata(
            connection,
            "public.social_media_posts",
            rows,
            "social_post_id",
        )
    return {"social_media_posts": [dict(row) for row in rows]}


@router.post("", status_code=201)
def create_social_media_post(
    post: SocialMediaPostInput,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, dict[str, Any]]:
    _validate_product(post.product_id)
    external_post_id = post.external_post_id.strip()
    if not external_post_id:
        raise HTTPException(status_code=422, detail="Post ID is required")
    values = post.model_dump()
    values["external_post_id"] = external_post_id
    values["post_title"] = (post.post_title or "").strip() or None
    values["post_url"] = (post.post_url or "").strip() or None
    statement = text(
        "INSERT INTO public.social_media_posts "
        "(product_id, platform, external_post_id, post_title, post_url, "
        "status) "
        "VALUES (:product_id, :platform, :external_post_id, :post_title, "
        ":post_url, :status) "
        "RETURNING social_post_id"
    )
    try:
        with engine.begin() as connection:
            created = connection.execute(
                statement, values
            ).mappings().first()
            if created is None:
                raise HTTPException(
                    status_code=500,
                    detail="Social media post could not be created",
                )
            row = connection.execute(
                text(_post_query("WHERE p.social_post_id = :social_post_id")),
                {"social_post_id": created["social_post_id"]},
            ).mappings().first()
            row = attach_timestamp_metadata(
                connection,
                "public.social_media_posts",
                [row],
                "social_post_id",
            )[0] if row is not None else None
    except IntegrityError as error:
        raise HTTPException(
            status_code=409,
            detail="A post with this platform and Post ID already exists",
        ) from error
    if row is None:
        raise HTTPException(
            status_code=500, detail="Social media post could not be loaded")
    return {"social_media_post": dict(row)}


@router.get("/{social_post_id}")
def get_social_media_post(
    social_post_id: int,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, dict[str, Any]]:
    statement = text(
        _post_query("WHERE p.social_post_id = :social_post_id")
    )
    with engine.connect() as connection:
        row = connection.execute(
            statement, {"social_post_id": social_post_id}
        ).mappings().first()
        row = attach_timestamp_metadata(
            connection,
            "public.social_media_posts",
            [row],
            "social_post_id",
        )[0] if row is not None else None
    if row is None:
        raise HTTPException(
            status_code=404, detail="Social media post not found")
    return {"social_media_post": dict(row)}


@router.put("/{social_post_id}")
def update_social_media_post(
    social_post_id: int,
    post: SocialMediaPostInput,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, dict[str, Any]]:
    _validate_product(post.product_id)
    external_post_id = post.external_post_id.strip()
    if not external_post_id:
        raise HTTPException(status_code=422, detail="Post ID is required")
    values = post.model_dump()
    values.update({
        "social_post_id": social_post_id,
        "external_post_id": external_post_id,
        "post_title": (post.post_title or "").strip() or None,
        "post_url": (post.post_url or "").strip() or None,
    })
    statement = text(
        "UPDATE public.social_media_posts "
        "SET product_id = :product_id, platform = :platform, "
        "external_post_id = :external_post_id, post_title = :post_title, "
        "post_url = :post_url, status = :status, "
        "updated_at = timezone('UTC', CURRENT_TIMESTAMP) "
        "WHERE social_post_id = :social_post_id "
        "RETURNING social_post_id"
    )
    try:
        with engine.begin() as connection:
            opt_in_utc_timestamp_metadata(connection)
            updated = connection.execute(
                statement, values
            ).mappings().first()
            if updated is None:
                raise HTTPException(
                    status_code=404, detail="Social media post not found"
                )
            row = connection.execute(
                text(_post_query("WHERE p.social_post_id = :social_post_id")),
                {"social_post_id": social_post_id},
            ).mappings().first()
            row = attach_timestamp_metadata(
                connection,
                "public.social_media_posts",
                [row],
                "social_post_id",
            )[0] if row is not None else None
    except IntegrityError as error:
        raise HTTPException(
            status_code=409,
            detail="A post with this platform and Post ID already exists",
        ) from error
    if row is None:
        raise HTTPException(
            status_code=404, detail="Social media post not found")
    return {"social_media_post": dict(row)}


@router.delete("/{social_post_id}")
def delete_social_media_post(
    social_post_id: int,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, int]:
    statement = text(
        "DELETE FROM public.social_media_posts "
        "WHERE social_post_id = :social_post_id "
        "RETURNING social_post_id"
    )
    with engine.begin() as connection:
        deleted = connection.execute(
            statement, {"social_post_id": social_post_id}
        ).mappings().first()
    if deleted is None:
        raise HTTPException(
            status_code=404, detail="Social media post not found")
    return {"social_post_id": deleted["social_post_id"]}
