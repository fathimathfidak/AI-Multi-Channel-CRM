"""Administrator-only company reporting routes."""

from datetime import datetime, time, timezone
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text

from backend.auth import admin_user
from backend.date_time import (
    IST,
    attach_timestamp_metadata,
    normalize_datetime_input,
    timestamp_calendar_date_sql,
    timestamp_range_sql,
)
from backend.database import engine


router = APIRouter(prefix="/admin/company-reports", tags=["company-reports"])


@router.get("/monthly-sales")
def monthly_sales_report(
    month: int = Query(ge=1, le=12),
    year: int = Query(ge=1, le=9998),
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, list[dict[str, Any]]]:
    start_date = datetime(year, month, 1)
    end_date = (
        datetime(year + 1, 1, 1)
        if month == 12
        else datetime(year, month + 1, 1)
    )
    standardized_start = datetime.combine(
        start_date.date(),
        time.min,
        tzinfo=IST,
    ).astimezone(timezone.utc)
    standardized_end = datetime.combine(
        end_date.date(),
        time.min,
        tzinfo=IST,
    ).astimezone(timezone.utc)
    statement = text(
        """
         SELECT s.sale_id, p.product_name, ms.name AS sale_source,
             s.sale_price,
               s.sale_discount, s.sale_paid, s.created_at,
               sale_status_lookup."values" AS sale_status,
               payment_status_lookup."values" AS payment_status
        FROM public.sales AS s
        LEFT JOIN public.products AS p ON p.product_id = s.product_id
        LEFT JOIN public.leads AS l ON l.lead_id = s.lead_id
        LEFT JOIN public.market_sources AS ms
            ON ms.market_source_id = l.market_source_id
        LEFT JOIN public.sale_status AS sale_status_lookup
            ON sale_status_lookup.id = s.sale_status
        LEFT JOIN public.payment_status AS payment_status_lookup
            ON payment_status_lookup.id = s.payment_status
        WHERE (
            (
                EXISTS (
                    SELECT 1
                    FROM public.crm_timestamp_metadata AS timestamp_metadata
                    WHERE timestamp_metadata.entity_name = 'public.sales'
                      AND timestamp_metadata.record_id = s.sale_id::TEXT
                      AND timestamp_metadata.field_name = 'created_at'
                      AND timestamp_metadata.convention = 'utc-v1'
                )
                AND EXTRACT(EPOCH FROM s.created_at) >= :standardized_start
                AND EXTRACT(EPOCH FROM s.created_at) < :standardized_end
            )
            OR (
                NOT EXISTS (
                    SELECT 1
                    FROM public.crm_timestamp_metadata AS timestamp_metadata
                    WHERE timestamp_metadata.entity_name = 'public.sales'
                      AND timestamp_metadata.record_id = s.sale_id::TEXT
                      AND timestamp_metadata.field_name = 'created_at'
                      AND timestamp_metadata.convention = 'utc-v1'
                )
                AND s.created_at >= :start_date
                AND s.created_at < :end_date
            )
        )
        ORDER BY s.created_at DESC, s.sale_id DESC
        """
    )
    with engine.connect() as connection:
        rows = connection.execute(
            statement,
            {
                "start_date": start_date,
                "end_date": end_date,
                "standardized_start": standardized_start.timestamp(),
                "standardized_end": standardized_end.timestamp(),
            },
        ).mappings().all()
        rows = attach_timestamp_metadata(
            connection,
            "public.sales",
            rows,
            "sale_id",
        )

    sales = []
    for row in rows:
        sale = dict(row)
        for field in ("sale_price", "sale_discount", "sale_paid"):
            value = sale.get(field)
            sale[field] = "" if value is None else str(value)
        sales.append(sale)
    return {"sales": sales}


@router.get("/yearly-sales")
def yearly_sales_report(
    year: int = Query(ge=1, le=9998),
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    start_date = datetime(year, 1, 1)
    end_date = datetime(year + 1, 1, 1)
    standardized_start = normalize_datetime_input(start_date).timestamp()
    standardized_end = normalize_datetime_input(end_date).timestamp()
    calendar_date = timestamp_calendar_date_sql(
        "public.sales",
        "s.sale_id",
        "s.created_at",
        "created_at",
    )
    date_range = timestamp_range_sql(
        "public.sales",
        "s.sale_id",
        "s.created_at",
        "created_at",
    )
    statement = text(
        f"""
        WITH filtered_sales AS (
            SELECT s.sale_id, s.sale_status, s.sale_price, s.sale_paid, s.sale_due,
                   ps."values" AS payment_status,
                   {calendar_date} AS sale_date
            FROM public.sales AS s
            LEFT JOIN public.payment_status AS ps
                ON ps.id = s.payment_status
            WHERE {date_range}
        ),
        months AS (
            SELECT generate_series(1, 12) AS month_number
        )
        SELECT months.month_number,
               COUNT(filtered_sales.sale_id) AS sales_count,
               COUNT(filtered_sales.sale_id)
                   FILTER (WHERE filtered_sales.sale_status = 1) AS draft_sales,
               COUNT(filtered_sales.sale_id)
                   FILTER (WHERE filtered_sales.sale_status = 2) AS confirmed_sales,
               COUNT(filtered_sales.sale_id)
                   FILTER (WHERE filtered_sales.sale_status = 3) AS completed_sales,
               COUNT(filtered_sales.sale_id)
                   FILTER (WHERE filtered_sales.sale_status = 4) AS cancelled_sales,
               COUNT(filtered_sales.sale_id)
                   FILTER (WHERE LOWER(filtered_sales.payment_status) = 'paid')
                   AS paid_sales,
               COALESCE(SUM(filtered_sales.sale_price), 0) AS total_revenue,
               COALESCE(SUM(filtered_sales.sale_paid), 0) AS paid_amount,
               COALESCE(
                   SUM(COALESCE(
                       filtered_sales.sale_due,
                       filtered_sales.sale_price
                           - COALESCE(filtered_sales.sale_paid, 0)
                   )),
                   0
               ) AS outstanding_amount
        FROM months
        LEFT JOIN filtered_sales
            ON EXTRACT(MONTH FROM filtered_sales.sale_date) = months.month_number
        GROUP BY months.month_number
        ORDER BY months.month_number
        """
    )
    with engine.connect() as connection:
        rows = connection.execute(
            statement,
            {
                "start_date": start_date,
                "end_date": end_date,
                "standardized_start_epoch": standardized_start,
                "standardized_end_epoch": standardized_end,
            },
        ).mappings().all()

    amount_fields = ("total_revenue", "paid_amount", "outstanding_amount")
    count_fields = (
        "sales_count",
        "draft_sales",
        "confirmed_sales",
        "completed_sales",
        "cancelled_sales",
        "paid_sales",
    )
    monthly_breakdown = []
    for row in rows:
        month = {"month": int(row["month_number"])}
        month.update(
            {
                field: int(row[field] or 0)
                for field in count_fields
            }
        )
        month.update(
            {
                field: str(row[field] or 0)
                for field in amount_fields
            }
        )
        monthly_breakdown.append(month)

    summary = {
        field: sum(month[field] for month in monthly_breakdown)
        for field in count_fields
    }
    summary.update(
        {
            field: str(
                sum(
                    (Decimal(month[field]) for month in monthly_breakdown),
                    Decimal("0"),
                )
            )
            for field in amount_fields
        }
    )
    return {
        "year": year,
        "summary": summary,
        "monthly_breakdown": monthly_breakdown,
    }
