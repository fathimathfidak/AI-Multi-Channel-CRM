"""Administrator-only company reporting routes."""

from datetime import datetime, time, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text

from backend.auth import admin_user
from backend.date_time import IST, attach_timestamp_metadata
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
