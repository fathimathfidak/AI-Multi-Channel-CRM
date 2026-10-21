"""Administrator product listing, creation, and image upload routes."""

from decimal import Decimal, InvalidOperation
import mimetypes
from pathlib import Path
import re
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from backend.auth import admin_user
from backend.database import engine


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
            updated_at = CURRENT_TIMESTAMP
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
