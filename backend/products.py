"""Administrator product listing, creation, and image upload routes."""

from decimal import Decimal, InvalidOperation
import mimetypes
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
import requests
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from backend.auth import admin_user
from backend.config import meta_graph_api_version
from backend.database import engine
from backend.facebook_integration import (
    get_active_facebook_accounts,
    get_connected_facebook_page,
)


class PublishFacebookRequest(BaseModel):
    social_account_id: int | None = None
    page_id: str | None = None


router = APIRouter(prefix="/admin/products", tags=["products"])
category_router = APIRouter(
    prefix="/admin/product-categories",
    tags=["product-categories"],
)

PRODUCTS_UPLOAD_DIR = Path(__file__).resolve(
).parent.parent / "uploads" / "products"
MAX_IMAGE_SIZE = 5 * 1024 * 1024

IMAGE_TYPES = {
    "image/jpeg": ("jpg", b"\xff\xd8\xff"),
    "image/png": ("png", b"\x89PNG\r\n\x1a\n"),
    "image/gif": ("gif", b"GIF8"),
    "image/webp": ("webp", b"RIFF"),
}

IMAGE_FILENAME_PATTERN = re.compile(
    r"^[a-f0-9]{32}\.(?:jpg|png|gif|webp)$"
)


def _decimal_or_none(value: str | None, label: str) -> str | None:
    if value is None or not value.strip():
        return None

    try:
        amount = Decimal(value.strip())
    except InvalidOperation as error:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid {label}",
        ) from error

    if not amount.is_finite() or amount < 0:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid {label}",
        )

    # Only percentage fields have a maximum of 100.
    if label in ("tax percentage", "discount percentage") and amount > 100:
        raise HTTPException(
            status_code=422,
            detail=f"{label.capitalize()} must be between 0 and 100",
        )

    return str(amount)


def _parse_category_id(value: str | None) -> int | None:
    if value is None or not value.strip():
        return None

    try:
        category_id = int(value)
    except ValueError as error:
        raise HTTPException(
            status_code=422,
            detail="Invalid product category",
        ) from error

    if category_id < 1:
        raise HTTPException(
            status_code=422,
            detail="Invalid product category",
        )

    with engine.connect() as connection:
        category = connection.execute(
            text(
                "SELECT category_id FROM public.product_categories "
                "WHERE category_id = :category_id"
            ),
            {"category_id": category_id},
        ).first()

    if category is None:
        raise HTTPException(
            status_code=422,
            detail="Invalid product category",
        )

    return category_id


@category_router.get("")
def list_active_product_categories(
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, list[dict[str, Any]]]:
    statement = text(
        "SELECT category_id, title FROM public.product_categories "
        "WHERE status = 1 ORDER BY title ASC"
    )

    with engine.connect() as connection:
        rows = connection.execute(statement).mappings().all()

    return {"categories": [dict(row) for row in rows]}


async def _read_product_image(
    image: UploadFile,
) -> tuple[str, bytes]:
    image_type = IMAGE_TYPES.get(image.content_type or "")

    if image_type is None:
        raise HTTPException(
            status_code=422,
            detail="Upload a JPEG, PNG, GIF, or WebP image",
        )

    content = await image.read(MAX_IMAGE_SIZE + 1)

    if len(content) > MAX_IMAGE_SIZE:
        raise HTTPException(
            status_code=413,
            detail="Image must be 5 MB or smaller",
        )

    extension, signature = image_type

    if not content.startswith(signature):
        raise HTTPException(
            status_code=422,
            detail="The uploaded file is not a valid image",
        )

    if extension == "webp" and content[8:12] != b"WEBP":
        raise HTTPException(
            status_code=422,
            detail="The uploaded file is not a valid image",
        )

    return extension, content


@router.get("")
def list_products(
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, list[dict[str, Any]]]:
    statement = text(
        """
        SELECT
            p.product_id,
            p.product_name,
            p.product_code,
            p.product_description,
            p.image_path,
            p.cost_price,
            p.selling_price,
            p.tax_percentage,
            p.discount_percentage,
            p.status,
            p.created_at,
            p.updated_at,
            p.category_id,
            c.title AS category_title
        FROM public.products AS p
        LEFT JOIN public.product_categories AS c
            ON c.category_id = p.category_id
        ORDER BY p.product_id DESC
        """
    )

    with engine.connect() as connection:
        rows = connection.execute(statement).mappings().all()

    return {"products": [dict(row) for row in rows]}


@router.post("", status_code=201)
async def create_product(
    product_name: str = Form(..., min_length=1, max_length=255),
    product_description: str | None = Form(default=None),
    product_code: str | None = Form(default=None, max_length=100),
    cost_price: str | None = Form(default=None),
    selling_price: str | None = Form(default=None),
    tax_percentage: str | None = Form(default=None),
    discount_percentage: str | None = Form(default=None),
    status: int = Form(default=1),
    category_id: str | None = Form(default=None),
    image: UploadFile = File(...),
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, dict[str, Any]]:
    name = product_name.strip()

    if not name:
        raise HTTPException(
            status_code=422,
            detail="Product name is required",
        )

    if status not in (1, 2):
        raise HTTPException(
            status_code=422,
            detail="Invalid product status",
        )

    parsed_category_id = _parse_category_id(category_id)

    cost_value = _decimal_or_none(cost_price, "cost price")
    selling_value = _decimal_or_none(selling_price, "selling price")
    tax_value = _decimal_or_none(tax_percentage, "tax percentage")
    discount_value = _decimal_or_none(
        discount_percentage,
        "discount percentage",
    )

    extension, content = await _read_product_image(image)

    filename = f"{uuid4().hex}.{extension}"

    PRODUCTS_UPLOAD_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    image_file = PRODUCTS_UPLOAD_DIR / filename
    image_file.write_bytes(content)

    image_path = f"/admin/products/images/{filename}"

    try:
        statement = text(
            """
            INSERT INTO public.products
                (
                    product_name,
                    product_description,
                    image_path,
                    product_code,
                    cost_price,
                    selling_price,
                    tax_percentage,
                    discount_percentage,
                    status,
                    category_id,
                    created_by,
                    updated_by
                )
            VALUES
                (
                    :product_name,
                    :product_description,
                    :image_path,
                    :product_code,
                    :cost_price,
                    :selling_price,
                    :tax_percentage,
                    :discount_percentage,
                    :status,
                    :category_id,
                    :admin_id,
                    :admin_id
                )
            RETURNING
                product_id,
                product_name,
                product_code,
                product_description,
                image_path,
                cost_price,
                selling_price,
                tax_percentage,
                discount_percentage,
                status,
                category_id,
                created_at,
                updated_at
            """
        )

        with engine.begin() as connection:
            product = connection.execute(
                statement,
                {
                    "product_name": name,
                    "product_description": product_description or None,
                    "image_path": image_path,
                    "product_code": product_code or None,
                    "cost_price": cost_value,
                    "selling_price": selling_value,
                    "tax_percentage": tax_value,
                    "discount_percentage": discount_value,
                    "status": status,
                    "category_id": parsed_category_id,
                    "admin_id": user["user_id"],
                },
            ).mappings().first()

        if product is None:
            raise HTTPException(
                status_code=500,
                detail="Product could not be created",
            )

    except (HTTPException, SQLAlchemyError):
        image_file.unlink(missing_ok=True)
        raise

    return {"product": dict(product)}


@router.get("/{product_id}")
def get_product(
    product_id: int,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, dict[str, Any]]:
    statement = text(
        """
        SELECT
            p.product_id,
            p.product_name,
            p.product_code,
            p.product_description,
            p.image_path,
            p.cost_price,
            p.selling_price,
            p.tax_percentage,
            p.discount_percentage,
            p.status,
            p.created_at,
            p.updated_at,
            p.category_id,
            c.title AS category_title
        FROM public.products AS p
        LEFT JOIN public.product_categories AS c
            ON c.category_id = p.category_id
        WHERE p.product_id = :product_id
        """
    )

    with engine.connect() as connection:
        product = connection.execute(
            statement,
            {"product_id": product_id},
        ).mappings().first()

    if product is None:
        raise HTTPException(
            status_code=404,
            detail="Product not found",
        )

    return {"product": dict(product)}


@router.put("/{product_id}")
async def update_product(
    product_id: int,
    product_name: str = Form(..., min_length=1, max_length=255),
    product_description: str | None = Form(default=None),
    product_code: str | None = Form(default=None, max_length=100),
    cost_price: str | None = Form(default=None),
    selling_price: str | None = Form(default=None),
    tax_percentage: str | None = Form(default=None),
    discount_percentage: str | None = Form(default=None),
    status: int = Form(default=1),
    category_id: str | None = Form(default=None),
    image: UploadFile | None = File(default=None),
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, dict[str, Any]]:
    name = product_name.strip()

    if not name:
        raise HTTPException(
            status_code=422,
            detail="Product name is required",
        )

    if status not in (1, 2):
        raise HTTPException(
            status_code=422,
            detail="Invalid product status",
        )

    parsed_category_id = _parse_category_id(category_id)

    cost_value = _decimal_or_none(cost_price, "cost price")
    selling_value = _decimal_or_none(selling_price, "selling price")
    tax_value = _decimal_or_none(tax_percentage, "tax percentage")
    discount_value = _decimal_or_none(
        discount_percentage,
        "discount percentage",
    )

    lookup = text(
        "SELECT image_path, category_id "
        "FROM public.products "
        "WHERE product_id = :product_id"
    )

    with engine.connect() as connection:
        existing = connection.execute(
            lookup,
            {"product_id": product_id},
        ).mappings().first()

    if existing is None:
        raise HTTPException(
            status_code=404,
            detail="Product not found",
        )

    if category_id is None:
        parsed_category_id = existing.get("category_id")

    image_file: Path | None = None
    image_path = existing["image_path"]

    if image is not None and image.filename:
        extension, content = await _read_product_image(image)

        filename = f"{uuid4().hex}.{extension}"

        PRODUCTS_UPLOAD_DIR.mkdir(
            parents=True,
            exist_ok=True,
        )

        image_file = PRODUCTS_UPLOAD_DIR / filename
        image_file.write_bytes(content)

        image_path = f"/admin/products/images/{filename}"

    statement = text(
        """
        UPDATE public.products
        SET
            product_name = :product_name,
            product_description = :product_description,
            image_path = :image_path,
            product_code = :product_code,
            cost_price = :cost_price,
            selling_price = :selling_price,
            tax_percentage = :tax_percentage,
            discount_percentage = :discount_percentage,
            status = :status,
            category_id = :category_id,
            updated_by = :admin_id,
            updated_at = timezone('UTC', CURRENT_TIMESTAMP)
        WHERE product_id = :product_id
        RETURNING
            product_id,
            product_name,
            product_code,
            product_description,
            image_path,
            cost_price,
            selling_price,
            tax_percentage,
            discount_percentage,
            status,
            category_id,
            created_at,
            updated_at
        """
    )

    try:
        with engine.begin() as connection:
            product = connection.execute(
                statement,
                {
                    "product_id": product_id,
                    "product_name": name,
                    "product_description": product_description or None,
                    "image_path": image_path,
                    "product_code": product_code or None,
                    "cost_price": cost_value,
                    "selling_price": selling_value,
                    "tax_percentage": tax_value,
                    "discount_percentage": discount_value,
                    "status": status,
                    "category_id": parsed_category_id,
                    "admin_id": user["user_id"],
                },
            ).mappings().first()

        if product is None:
            raise HTTPException(
                status_code=404,
                detail="Product not found",
            )

    except (HTTPException, SQLAlchemyError):
        if image_file is not None:
            image_file.unlink(missing_ok=True)
        raise

    return {"product": dict(product)}


@router.delete("/{product_id}")
def delete_product(
    product_id: int,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, int]:
    statement = text(
        "DELETE FROM public.products "
        "WHERE product_id = :product_id "
        "RETURNING product_id"
    )

    with engine.begin() as connection:
        deleted = connection.execute(
            statement,
            {"product_id": product_id},
        ).mappings().first()

    if deleted is None:
        raise HTTPException(
            status_code=404,
            detail="Product not found",
        )

    return {"product_id": deleted["product_id"]}


@router.get("/images/{filename}")
def get_product_image(filename: str) -> FileResponse:
    if not IMAGE_FILENAME_PATTERN.fullmatch(filename):
        raise HTTPException(
            status_code=404,
            detail="Image not found",
        )

    image_path = PRODUCTS_UPLOAD_DIR / filename

    if not image_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="Image not found",
        )

    media_type = mimetypes.guess_type(
        filename
    )[0] or "application/octet-stream"

    return FileResponse(
        image_path,
        media_type=media_type,
    )


@router.post("/{product_id}/publish/facebook")
def publish_product_to_facebook(
    product_id: int,
    payload: PublishFacebookRequest | None = Body(default=None),
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    with engine.connect() as connection:
        product = connection.execute(
            text(
                "SELECT product_id, product_name, product_code, "
                "product_description, image_path, selling_price "
                "FROM public.products WHERE product_id = :product_id"
            ),
            {"product_id": product_id},
        ).mappings().first()

    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")

    connected_accounts = get_active_facebook_accounts(db_engine=engine)
    req_account_id = payload.social_account_id if payload else None
    req_page_id = payload.page_id if payload else None

    selected_social_account_id: int | None = None
    token: str | None = None
    page_id: str | None = None

    if connected_accounts:
        if req_account_id is None and req_page_id is None:
            raise HTTPException(
                status_code=422,
                detail="Please select a connected Facebook Page to publish this vehicle advertisement.",
            )
        connected_page = get_connected_facebook_page(
            social_account_id=req_account_id,
            page_id=req_page_id,
            db_engine=engine,
        )
        if not connected_page:
            raise HTTPException(
                status_code=404,
                detail="Selected Facebook Page is not connected or inactive.",
            )
        token, page_id, selected_social_account_id = connected_page
    else:
        token = os.getenv("META_PAGE_ACCESS_TOKEN")
        page_id = os.getenv("META_PAGE_ID", "me")
        selected_social_account_id = None

    if not token:
        raise HTTPException(
            status_code=503,
            detail="Facebook Page access token is not configured",
        )

    with engine.connect() as connection:
        existing_query = (
            "SELECT social_post_id, external_post_id, status, social_account_id "
            "FROM public.social_media_posts "
            "WHERE product_id = :product_id AND platform = 'Facebook' "
        )
        params: dict[str, Any] = {"product_id": product_id}
        if selected_social_account_id is not None:
            existing_query += "AND (social_account_id = :social_account_id OR social_account_id IS NULL) "
            params["social_account_id"] = selected_social_account_id
        existing_query += "ORDER BY social_post_id DESC LIMIT 1"

        existing_post = connection.execute(
            text(existing_query),
            params,
        ).mappings().first()

    if existing_post and existing_post.get("status", 1) == 1:
        raise HTTPException(
            status_code=409,
            detail="Vehicle advertisement is already published to Facebook",
        )

    try:
        version = meta_graph_api_version().removeprefix("v")
    except RuntimeError as error:
        raise HTTPException(
            status_code=503,
            detail="Meta Graph API version is misconfigured",
        ) from error

    if existing_post and existing_post.get("status") == 2:
        photo_id = str(existing_post["external_post_id"]).strip()
        actual_post_id = None
        try:
            photo_response = requests.get(
                f"https://graph.facebook.com/v{version}/{photo_id}",
                params={"fields": "post_id", "access_token": token},
                timeout=20,
            )
            photo_data = (
                photo_response.json() if photo_response.ok else {}
            )
            if isinstance(photo_data, dict) and photo_data.get("post_id"):
                actual_post_id = str(photo_data["post_id"]).strip()
        except requests.RequestException:
            pass

        if not actual_post_id:
            raise HTTPException(
                status_code=502,
                detail=(
                    f"Photo was published to Facebook (Photo ID: {photo_id}), "
                    "but Page post ID resolution failed. Retry to complete mapping."
                ),
            )

        post_url = f"https://www.facebook.com/{actual_post_id}"
        update_statement = text(
            "UPDATE public.social_media_posts "
            "SET external_post_id = :external_post_id, post_url = :post_url, "
            "social_account_id = COALESCE(:social_account_id, social_account_id), "
            "status = 1, updated_at = timezone('UTC', CURRENT_TIMESTAMP) "
            "WHERE social_post_id = :social_post_id"
        )
        try:
            with engine.begin() as connection:
                connection.execute(
                    update_statement,
                    {
                        "social_post_id": existing_post["social_post_id"],
                        "external_post_id": actual_post_id,
                        "post_url": post_url,
                        "social_account_id": selected_social_account_id,
                    },
                )
        except Exception as error:
            raise HTTPException(
                status_code=500,
                detail=(
                    f"Vehicle was published to Facebook (Post ID: {actual_post_id}), "
                    "but updating CRM post mapping failed"
                ),
            ) from error

        return {
            "success": True,
            "social_post_id": existing_post["social_post_id"],
            "product_id": product_id,
            "platform": "Facebook",
            "external_post_id": actual_post_id,
            "post_url": post_url,
            "social_account_id": selected_social_account_id,
            "page_id": page_id,
        }

    image_rel_path = product["image_path"]
    if not image_rel_path:
        raise HTTPException(
            status_code=422,
            detail="Vehicle image is required to publish advertisement",
        )

    image_filename = Path(image_rel_path).name
    image_file = PRODUCTS_UPLOAD_DIR / image_filename
    if not image_file.is_file():
        raise HTTPException(
            status_code=422,
            detail="Vehicle image file not found on server",
        )

    lines = [str(product["product_name"])]
    if product.get("selling_price") is not None:
        lines.append(f"Price: {product['selling_price']}")
    if product.get("product_code"):
        lines.append(f"Vehicle Code: {product['product_code']}")
    if product.get("product_description"):
        lines.append(f"{product['product_description']}")
    caption = "\n".join(lines).strip()

    url = f"https://graph.facebook.com/v{version}/{page_id}/photos"
    try:
        with image_file.open("rb") as stream:
            response = requests.post(
                url,
                data={"caption": caption, "access_token": token},
                files={"source": stream},
                timeout=20,
            )
    except requests.RequestException as error:
        raise HTTPException(
            status_code=502,
            detail="Unable to contact Facebook Graph API",
        ) from error

    try:
        data = response.json()
    except ValueError as error:
        raise HTTPException(
            status_code=502,
            detail="Facebook returned invalid response",
        ) from error

    if not response.ok or not isinstance(data, dict) or "error" in data:
        error_msg = (
            data.get("error", {}).get("message")
            if isinstance(data, dict) and isinstance(data.get("error"), dict)
            else "Facebook rejected the post"
        )
        raise HTTPException(
            status_code=502,
            detail=f"Facebook API error: {error_msg}",
        )

    actual_post_id = str(data.get("post_id") or "").strip()
    if not actual_post_id and data.get("id"):
        photo_id = str(data["id"]).strip()
        try:
            photo_response = requests.get(
                f"https://graph.facebook.com/v{version}/{photo_id}",
                params={"fields": "post_id", "access_token": token},
                timeout=20,
            )
            photo_data = (
                photo_response.json() if photo_response.ok else {}
            )
            if isinstance(photo_data, dict) and photo_data.get("post_id"):
                actual_post_id = str(photo_data["post_id"]).strip()
        except requests.RequestException:
            pass

    if not actual_post_id:
        photo_id = str(data.get("id") or "").strip()
        if photo_id:
            try:
                with engine.begin() as connection:
                    connection.execute(
                        text(
                            "INSERT INTO public.social_media_posts "
                            "(product_id, platform, external_post_id, post_title, post_url, status, social_account_id) "
                            "VALUES "
                            "(:product_id, 'Facebook', :external_post_id, :post_title, NULL, 2, :social_account_id)"
                        ),
                        {
                            "product_id": product_id,
                            "external_post_id": photo_id,
                            "post_title": str(product["product_name"])[:255],
                            "social_account_id": selected_social_account_id,
                        },
                    )
            except Exception:
                pass
            raise HTTPException(
                status_code=502,
                detail=(
                    f"Photo was published to Facebook (Photo ID: {photo_id}), "
                    "but Page post ID resolution failed. Retry to complete mapping."
                ),
            )
        raise HTTPException(
            status_code=502,
            detail="Facebook Page post ID was not returned",
        )

    post_url = f"https://www.facebook.com/{actual_post_id}"
    statement = text(
        "INSERT INTO public.social_media_posts "
        "(product_id, platform, external_post_id, post_title, post_url, status, social_account_id) "
        "VALUES "
        "(:product_id, 'Facebook', :external_post_id, :post_title, :post_url, 1, :social_account_id) "
        "RETURNING social_post_id"
    )
    try:
        with engine.begin() as connection:
            created = connection.execute(
                statement,
                {
                    "product_id": product_id,
                    "external_post_id": actual_post_id,
                    "post_title": str(product["product_name"])[:255],
                    "post_url": post_url,
                    "social_account_id": selected_social_account_id,
                },
            ).mappings().first()
    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=(
                f"Vehicle was published to Facebook (Post ID: {actual_post_id}), "
                "but saving CRM post mapping failed"
            ),
        ) from error

    return {
        "success": True,
        "social_post_id": created["social_post_id"],
        "product_id": product_id,
        "platform": "Facebook",
        "external_post_id": actual_post_id,
        "post_url": post_url,
        "social_account_id": selected_social_account_id,
        "page_id": page_id,
    }


@router.post("/{product_id}/publish/instagram")
def publish_product_to_instagram(
    product_id: int,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    with engine.connect() as connection:
        product = connection.execute(
            text(
                "SELECT product_id, product_name, product_code, "
                "product_description, image_path, selling_price "
                "FROM public.products WHERE product_id = :product_id"
            ),
            {"product_id": product_id},
        ).mappings().first()

    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")

    with engine.connect() as connection:
        existing_post = connection.execute(
            text(
                "SELECT social_post_id FROM public.social_media_posts "
                "WHERE product_id = :product_id AND platform = 'Instagram' "
                "AND status = 1 LIMIT 1"
            ),
            {"product_id": product_id},
        ).mappings().first()

    if existing_post:
        raise HTTPException(
            status_code=409,
            detail="Vehicle advertisement is already published to Instagram",
        )

    with engine.connect() as connection:
        account = connection.execute(
            text(
                "SELECT social_account_id, external_account_id, username, "
                "access_token_encrypted, token_expires_at, granted_scopes "
                "FROM public.social_accounts "
                "WHERE platform = 'Instagram' AND status = 1 "
                "ORDER BY social_account_id LIMIT 1"
            )
        ).mappings().first()

    if account is None:
        raise HTTPException(
            status_code=503,
            detail="No active Instagram account connected",
        )

    granted_scopes = str(account.get("granted_scopes") or "")
    if "instagram_business_content_publish" not in granted_scopes:
        raise HTTPException(
            status_code=403,
            detail=(
                "Instagram account lacks instagram_business_content_publish "
                "permission"
            ),
        )

    try:
        from backend.instagram_integration import _valid_token

        token = _valid_token(account)
    except Exception as error:
        raise HTTPException(
            status_code=409,
            detail="Instagram connection needs to be reauthorized",
        ) from error

    try:
        version = meta_graph_api_version().removeprefix("v")
    except RuntimeError as error:
        raise HTTPException(
            status_code=503,
            detail="Meta Graph API version is misconfigured",
        ) from error

    image_rel_path = product.get("image_path")
    if not image_rel_path:
        raise HTTPException(
            status_code=422,
            detail="Vehicle image is required to publish advertisement",
        )

    image_filename = Path(image_rel_path).name
    image_file = PRODUCTS_UPLOAD_DIR / image_filename
    if not image_file.is_file():
        raise HTTPException(
            status_code=422,
            detail="Vehicle image file not found on server",
        )

    if str(image_rel_path).startswith("https://"):
        image_url = str(image_rel_path)
    else:
        base_url = (
            os.getenv("PUBLIC_APP_URL")
            or os.getenv("BACKEND_PUBLIC_URL")
            or os.getenv("NEXT_PUBLIC_API_URL", "")
        ).rstrip("/")
        image_url = (
            f"{base_url}{image_rel_path}" if base_url else str(image_rel_path)
        )

    parsed_image_url = urlparse(image_url)
    if (
        not image_url.startswith("https://")
        or not parsed_image_url.hostname
        or parsed_image_url.hostname in ("localhost", "127.0.0.1", "::1")
    ):
        raise HTTPException(
            status_code=422,
            detail=(
                "Instagram requires a publicly accessible HTTPS image URL. "
                "Local image path cannot be published directly to Instagram."
            ),
        )

    lines = [str(product["product_name"])]
    if product.get("selling_price") is not None:
        lines.append(f"Price: {product['selling_price']}")
    if product.get("product_code"):
        lines.append(f"Vehicle Code: {product['product_code']}")
    if product.get("product_description"):
        lines.append(f"{product['product_description']}")
    caption = "\n".join(lines).strip()

    ig_user_id = str(account["external_account_id"])
    create_container_url = (
        f"https://graph.instagram.com/v{version}/{ig_user_id}/media"
    )
    try:
        container_response = requests.post(
            create_container_url,
            data={
                "image_url": image_url,
                "caption": caption,
                "access_token": token,
            },
            timeout=20,
        )
    except requests.RequestException as error:
        raise HTTPException(
            status_code=502,
            detail="Unable to contact Instagram Graph API for container creation",
        ) from error

    try:
        container_data = container_response.json()
    except ValueError as error:
        raise HTTPException(
            status_code=502,
            detail="Instagram returned invalid container response",
        ) from error

    if (
        not container_response.ok
        or not isinstance(container_data, dict)
        or "error" in container_data
    ):
        error_msg = (
            container_data.get("error", {}).get("message")
            if isinstance(container_data, dict)
            and isinstance(container_data.get("error"), dict)
            else "Instagram rejected media container creation"
        )
        raise HTTPException(
            status_code=502,
            detail=f"Instagram API error: {error_msg}",
        )

    creation_id = container_data.get("id")
    if not creation_id:
        raise HTTPException(
            status_code=502,
            detail="Instagram container creation ID was not returned",
        )

    publish_url = (
        f"https://graph.instagram.com/v{version}/{ig_user_id}/media_publish"
    )
    try:
        publish_response = requests.post(
            publish_url,
            data={
                "creation_id": creation_id,
                "access_token": token,
            },
            timeout=20,
        )
    except requests.RequestException as error:
        raise HTTPException(
            status_code=502,
            detail="Unable to contact Instagram Graph API for media publishing",
        ) from error

    try:
        publish_data = publish_response.json()
    except ValueError as error:
        raise HTTPException(
            status_code=502,
            detail="Instagram returned invalid media publish response",
        ) from error

    if (
        not publish_response.ok
        or not isinstance(publish_data, dict)
        or "error" in publish_data
    ):
        error_msg = (
            publish_data.get("error", {}).get("message")
            if isinstance(publish_data, dict)
            and isinstance(publish_data.get("error"), dict)
            else "Instagram rejected media publish"
        )
        raise HTTPException(
            status_code=502,
            detail=f"Instagram API error: {error_msg}",
        )

    final_media_id = str(publish_data.get("id") or "")
    if not final_media_id:
        raise HTTPException(
            status_code=502,
            detail="Instagram published media ID was not returned",
        )

    permalink_url = (
        f"https://graph.instagram.com/v{version}/{final_media_id}"
    )
    post_url = None
    try:
        permalink_response = requests.get(
            permalink_url,
            params={"fields": "permalink", "access_token": token},
            timeout=20,
        )
        if permalink_response.ok:
            permalink_data = permalink_response.json()
            if (
                isinstance(permalink_data, dict)
                and permalink_data.get("permalink")
            ):
                post_url = str(permalink_data["permalink"]).strip() or None
    except requests.RequestException:
        post_url = None

    statement = text(
        "INSERT INTO public.social_media_posts "
        "(product_id, platform, external_post_id, post_title, post_url, status) "
        "VALUES "
        "(:product_id, :platform, :external_post_id, :post_title, :post_url, 1) "
        "RETURNING social_post_id"
    )
    try:
        with engine.begin() as connection:
            created = connection.execute(
                statement,
                {
                    "product_id": product_id,
                    "platform": "Instagram",
                    "external_post_id": final_media_id,
                    "post_title": str(product["product_name"])[:255],
                    "post_url": post_url,
                },
            ).mappings().first()
    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=(
                f"Vehicle was published to Instagram (Media ID: {final_media_id}), "
                "but saving CRM post mapping failed"
            ),
        ) from error

    return {
        "success": True,
        "social_post_id": created["social_post_id"],
        "product_id": product_id,
        "platform": "Instagram",
        "external_post_id": final_media_id,
        "post_url": post_url,
    }