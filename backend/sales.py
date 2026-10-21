"""Administrator sales listing and creation routes."""

from decimal import Decimal
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from backend.auth import admin_user
from backend.database import engine


router = APIRouter(prefix="/admin/sales", tags=["sales"])


class SaleCreate(BaseModel):
    product_id: int
    lead_id: int
    sale_price: Decimal = Field(ge=0)
    sale_paid: Decimal | None = Field(default=None, ge=0)
    sale_due: Decimal | None = Field(default=None, ge=0)
    sale_tax: Decimal | None = Field(default=None, ge=0)
    sale_discount: Decimal | None = Field(default=None, ge=0)
    sale_status: int
    payment_status: int
    payment_method: str | None = Field(default=None, max_length=100)
    description: str | None = None


def _sale_response(row: Any) -> dict[str, Any]:
    result = dict(row)
    for field in (
        "product_id", "cost_price", "lead_id", "invoice_id",
        "sale_price", "sale_paid",
        "sale_due", "sale_tax", "sale_discount", "sale_status",
        "payment_status", "payment_method", "description", "created_by",
    ):
        value = result.get(field)
        result[field] = "" if value is None else str(value)
    return result


@router.get("")
def list_sales(
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, list[dict[str, Any]]]:
    statement = text(
        """
         SELECT s.sale_id, s.product_id, p.product_name,
             p.cost_price, s.lead_id, s.invoice_id,
               s.sale_price, s.sale_paid, s.sale_due, s.sale_tax,
               s.sale_discount, s.sale_status, s.payment_status,
               s.payment_method, s.description, s.created_at,
               concat_ws(' ', u.first_name, u.last_name) AS created_by
        FROM public.sales AS s
         LEFT JOIN public.products AS p ON p.product_id = s.product_id
        LEFT JOIN public.users AS u ON u.user_id = s.created_by
        ORDER BY s.sale_id DESC
        """
    )
    with engine.connect() as connection:
        rows = connection.execute(statement).mappings().all()
    return {"sales": [_sale_response(row) for row in rows]}


@router.get("/options")
def sales_options(
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, list[dict[str, Any]]]:
    statements = {
        "products": text(
            "SELECT product_id AS id, product_name AS label "
            "FROM public.products ORDER BY product_name, product_id"
        ),
        "leads": text(
            "SELECT lead_id AS id, company, name "
            "FROM public.leads ORDER BY lead_id DESC"
        ),
        "sale_statuses": text(
            'SELECT id, "values" AS label FROM public.sale_status ORDER BY id'
        ),
        "payment_statuses": text(
            'SELECT id, "values" AS label '
            'FROM public.payment_status ORDER BY id'
        ),
    }
    with engine.connect() as connection:
        return {
            key: [
                dict(row)
                for row in connection.execute(statement).mappings().all()
            ]
            for key, statement in statements.items()
        }


@router.post("", status_code=201)
def create_sale(
    sale: SaleCreate,
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    invoice_id = f"INV-{uuid4().hex.upper()}"
    statement = text(
        """
        INSERT INTO public.sales
            (product_id, lead_id, invoice_id, sale_price, sale_paid, sale_due,
             sale_tax, sale_discount, sale_status, payment_status,
             payment_method, description, created_by)
        VALUES
            (:product_id, :lead_id, :invoice_id, :sale_price, :sale_paid,
             :sale_due, :sale_tax, :sale_discount, :sale_status,
             :payment_status, :payment_method, :description, :created_by)
        RETURNING sale_id, invoice_id
        """
    )
    values = sale.model_dump()
    values.update({"invoice_id": invoice_id, "created_by": user["user_id"]})
    try:
        with engine.begin() as connection:
            created = connection.execute(statement, values).mappings().first()
    except IntegrityError as error:
        raise HTTPException(
            status_code=422,
            detail=(
                "Select valid lead, product, sale status, and payment "
                "status values."
            ),
        ) from error
    if created is None:
        raise HTTPException(
            status_code=500, detail="Sale could not be created"
        )
    return {
        "sale_id": created["sale_id"],
        "invoice_id": created["invoice_id"],
    }
