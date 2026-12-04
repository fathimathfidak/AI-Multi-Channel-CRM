"""Administrator sales listing and creation routes."""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from backend.auth import admin_user
from backend.date_time import (
    attach_timestamp_metadata,
    normalize_datetime_input,
    opt_in_utc_timestamp_metadata,
    timestamp_bound_sql,
    timestamp_range_sql,
    utc_naive,
    utc_now_naive,
)
from backend.database import engine
from backend.lead_scoring.v1.service import refresh_lead_safely


router = APIRouter(prefix="/admin/sales", tags=["sales"])


def get_sales_pipeline(
    connection: Any,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
) -> dict[str, int]:
    lead_filters = []
    sales_filters = []
    parameters: dict[str, Any] = {}
    if start_date is not None:
        parameters["start_date"] = start_date
    if end_date is not None:
        parameters["end_date"] = end_date
    if start_date is not None and end_date is not None:
        lead_filters.append(
            "AND " + timestamp_range_sql(
                "public.leads",
                "l.lead_id",
                "l.created_at",
                "created_at",
            )
        )
        sales_filters.append(
            "AND " + timestamp_range_sql(
                "public.sales",
                "s.sale_id",
                "s.created_at",
                "created_at",
            )
        )
        parameters["standardized_start_epoch"] = (
            normalize_datetime_input(start_date).timestamp()
        )
        parameters["standardized_end_epoch"] = (
            normalize_datetime_input(end_date).timestamp()
        )
    elif start_date is not None:
        for filters, entity_name, record_id, timestamp in (
            (lead_filters, "public.leads", "l.lead_id", "l.created_at"),
            (sales_filters, "public.sales", "s.sale_id", "s.created_at"),
        ):
            filters.append(
                "AND " + timestamp_bound_sql(
                    entity_name,
                    record_id,
                    timestamp,
                    "created_at",
                    ">=",
                    "start_date",
                    "standardized_start_epoch",
                )
            )
        parameters["standardized_start_epoch"] = (
            normalize_datetime_input(start_date).timestamp()
        )
    elif end_date is not None:
        for filters, entity_name, record_id, timestamp in (
            (lead_filters, "public.leads", "l.lead_id", "l.created_at"),
            (sales_filters, "public.sales", "s.sale_id", "s.created_at"),
        ):
            filters.append(
                "AND " + timestamp_bound_sql(
                    entity_name,
                    record_id,
                    timestamp,
                    "created_at",
                    "<",
                    "end_date",
                    "standardized_end_epoch",
                )
            )
        parameters["standardized_end_epoch"] = (
            normalize_datetime_input(end_date).timestamp()
        )

    statement = text(
        f"""
        /* sales_pipeline */
        WITH lead_total AS (
            SELECT COUNT(DISTINCT l.lead_id) AS total_leads
            FROM public.leads AS l
            WHERE TRUE {" ".join(lead_filters)}
        ),
        sales_by_status AS (
            SELECT status.id AS sale_status_id, COUNT(s.sale_id) AS sales_count
            FROM public.sales AS s
            JOIN public.sale_status AS status ON status.id = s.sale_status
            WHERE TRUE {" ".join(sales_filters)}
            GROUP BY status.id
        )
        SELECT lead_total.total_leads,
            COALESCE(MAX(sales_by_status.sales_count)
                FILTER (WHERE sales_by_status.sale_status_id = 1), 0)
                AS draft_sales,
            COALESCE(MAX(sales_by_status.sales_count)
                FILTER (WHERE sales_by_status.sale_status_id = 2), 0)
                AS confirmed_sales,
            COALESCE(MAX(sales_by_status.sales_count)
                FILTER (WHERE sales_by_status.sale_status_id = 3), 0)
                AS completed_sales,
            COALESCE(MAX(sales_by_status.sales_count)
                FILTER (WHERE sales_by_status.sale_status_id = 4), 0)
                AS cancelled_sales
        FROM lead_total
        LEFT JOIN sales_by_status ON TRUE
        GROUP BY lead_total.total_leads
        """
    )
    row = connection.execute(statement, parameters).mappings().first()
    if row is None:
        raise RuntimeError("Sales pipeline query returned no result")
    return {key: int(value or 0) for key, value in row.items()}


class SaleCreate(BaseModel):
    product_id: int
    lead_id: int
    created_at: datetime | None = None
    sale_price: Decimal = Field(ge=0)
    sale_paid: Decimal | None = Field(default=None, ge=0)
    sale_due: Decimal | None = Field(default=None, ge=0)
    sale_tax: Decimal | None = Field(default=None, ge=0)
    sale_discount: Decimal | None = Field(default=None, ge=0)
    sale_status: int
    payment_status: int
    payment_method: str | None = Field(default=None, max_length=100)
    description: str | None = None


class SaleUpdate(BaseModel):
    product_id: int | None = None
    lead_id: int | None = None
    created_at: datetime | None = None
    sale_price: Decimal | None = Field(default=None, ge=0)
    sale_paid: Decimal | None = Field(default=None, ge=0)
    sale_due: Decimal | None = Field(default=None, ge=0)
    sale_tax: Decimal | None = Field(default=None, ge=0)
    sale_discount: Decimal | None = Field(default=None, ge=0)
    sale_status: int | None = None
    payment_status: int | None = None
    payment_method: str | None = Field(default=None, max_length=100)
    description: str | None = None


def _sale_response(row: Any) -> dict[str, Any]:
    result = dict(row)
    result["timestamp_metadata"] = row.get("timestamp_metadata", {})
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
        rows = attach_timestamp_metadata(
            connection,
            "public.sales",
            rows,
            "sale_id",
        )
    return {"sales": [_sale_response(row) for row in rows]}


@router.get("/pipeline")
def sales_pipeline(
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, int]:
    with engine.connect() as connection:
        return get_sales_pipeline(connection)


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
             payment_method, description, created_at, created_by)
        VALUES
            (:product_id, :lead_id, :invoice_id, :sale_price, :sale_paid,
             :sale_due, :sale_tax, :sale_discount, :sale_status,
             :payment_status, :payment_method, :description, :created_at,
             :created_by)
        RETURNING sale_id, invoice_id, created_at
        """
    )
    values = sale.model_dump()
    values.update({
        "created_at": utc_naive(values["created_at"])
        if values["created_at"] is not None
        else utc_now_naive(),
        "invoice_id": invoice_id,
        "created_by": user["user_id"],
    })
    try:
        with engine.begin() as connection:
            opt_in_utc_timestamp_metadata(connection)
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
    refresh_lead_safely(int(values["lead_id"]))
    return {
        "sale_id": created["sale_id"],
        "invoice_id": created["invoice_id"],
        "created_at": created["created_at"],
        "timestamp_metadata": {"created_at": "utc-v1"},
    }


@router.patch("/{sale_id}")
def update_sale(
    sale_id: int,
    changes: SaleUpdate,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    values = changes.model_dump(exclude_unset=True)
    if not values:
        raise HTTPException(status_code=422, detail="No sale fields provided")
    if "created_at" in values:
        if values["created_at"] is None:
            raise HTTPException(
                status_code=422,
                detail="Sale Date & Time cannot be empty",
            )
        values["created_at"] = utc_naive(values["created_at"])

    allowed_fields = (
        "product_id",
        "lead_id",
        "created_at",
        "sale_price",
        "sale_paid",
        "sale_due",
        "sale_tax",
        "sale_discount",
        "sale_status",
        "payment_status",
        "payment_method",
        "description",
    )
    assignments = ", ".join(
        f"{field} = :{field}"
        for field in allowed_fields
        if field in values
    )
    values["sale_id"] = sale_id
    statement = text(
        f"""
        UPDATE public.sales
        SET {assignments}
        WHERE sale_id = :sale_id
        RETURNING sale_id, created_at, lead_id, sale_status
        """
    )
    try:
        with engine.begin() as connection:
            previous = connection.execute(
                text(
                    """
                    SELECT lead_id, sale_status
                    FROM public.sales
                    WHERE sale_id = :sale_id
                    """
                ),
                {"sale_id": sale_id},
            ).mappings().first()
            if previous is None:
                raise HTTPException(status_code=404, detail="Sale not found")
            if "created_at" in values:
                opt_in_utc_timestamp_metadata(connection)
            updated = connection.execute(statement, values).mappings().first()
            if updated is None:
                raise HTTPException(status_code=404, detail="Sale not found")
            updated_rows = attach_timestamp_metadata(
                connection,
                "public.sales",
                [updated],
                "sale_id",
            )
    except IntegrityError as error:
        raise HTTPException(
            status_code=422,
            detail=(
                "Select valid lead, product, sale status, and payment "
                "status values."
            ),
        ) from error

    updated = updated_rows[0]
    if (
        previous["lead_id"] != updated["lead_id"]
        or previous["sale_status"] != updated["sale_status"]
    ):
        if previous["lead_id"] is not None:
            refresh_lead_safely(int(previous["lead_id"]))
        if updated["lead_id"] is not None:
            refresh_lead_safely(int(updated["lead_id"]))

    return {
        "sale_id": updated["sale_id"],
        "created_at": updated["created_at"],
        "timestamp_metadata": updated["timestamp_metadata"],
    }
