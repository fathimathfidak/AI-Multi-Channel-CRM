"""Admin dashboard analytics built on top of the existing CRM database."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, TypedDict

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text

from backend.auth import admin_user
from backend.date_time import (
    IST,
    attach_timestamp_metadata,
    timestamp_calendar_date_sql,
    timestamp_range_sql,
)
from backend.database import engine
from backend.sales import get_sales_pipeline

router = APIRouter(prefix="/admin", tags=["admin-dashboard"])


class HotLeadData(TypedDict):
    name: str | None
    completed_sales_count: int


def _default_year_month() -> tuple[int, int | None]:
    now = datetime.now(IST)
    return now.year, now.month


def _standardized_epoch_bounds(
    start: datetime,
    end: datetime,
) -> tuple[float, float]:
    return (
        start.replace(tzinfo=IST).astimezone(timezone.utc).timestamp(),
        end.replace(tzinfo=IST).astimezone(timezone.utc).timestamp(),
    )


def _period_bounds(period: str, month: int | None, year: int | None) -> tuple[datetime, datetime]:
    selected_year = year or _default_year_month()[0]
    if period == "month":
        selected_month = month or _default_year_month()[1] or 1
        start = datetime(selected_year, selected_month, 1)
        end = datetime(
            selected_year + 1,
            1,
            1,
        ) if selected_month == 12 else datetime(selected_year, selected_month + 1, 1)
        return start, end
    start = datetime(selected_year, 1, 1)
    end = datetime(selected_year + 1, 1, 1)
    return start, end


def _normalize_decimal(value: Any) -> float:
    if value is None:
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _normalize_datetime_value(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, str):
        return value
    return str(value)


def _normalize_hot_lead(value: Any) -> HotLeadData:
    if value is None:
        return {"name": None, "completed_sales_count": 0}

    name = value.get("name")
    if not isinstance(name, str) or not name.strip():
        return {"name": None, "completed_sales_count": 0}

    return {
        "name": name.strip(),
        "completed_sales_count": int(value.get("completed_sales_count") or 0),
    }


def _current_lead_status_clause() -> str:
    return """
        CASE
            WHEN active_assignment.user_id IS NOT NULL THEN 'Assigned'
            ELSE 'Unassigned'
        END
    """


def get_dashboard_data(
    period: str = "year",
    month: int | None = None,
    year: int | None = None,
) -> dict[str, Any]:
    """Build the analytics payload for the admin dashboard from real CRM tables."""
    start, end = _period_bounds(period, month, year)
    standardized_start_epoch, standardized_end_epoch = (
        _standardized_epoch_bounds(start, end)
    )
    period_parameters = {
        "start_date": start,
        "end_date": end,
        "standardized_start_epoch": standardized_start_epoch,
        "standardized_end_epoch": standardized_end_epoch,
    }

    summary_query = text(
        f"""
        /* summary */
        SELECT
            (
                SELECT COUNT(*)
                FROM public.leads AS lead
                WHERE {timestamp_range_sql("public.leads", "lead.lead_id", "lead.created_at", "created_at")}
            ) AS total_leads,
            (
                SELECT COUNT(*)
                FROM public.sales AS sale
                WHERE {timestamp_range_sql("public.sales", "sale.sale_id", "sale.created_at", "created_at")}
            ) AS total_sales,
            (
                SELECT COALESCE(SUM(sale.sale_price), 0)
                FROM public.sales AS sale
                WHERE {timestamp_range_sql("public.sales", "sale.sale_id", "sale.created_at", "created_at")}
            ) AS total_revenue,
            (
                SELECT COALESCE(SUM(COALESCE(sale.sale_due, sale.sale_price - COALESCE(sale.sale_paid, 0))), 0)
                FROM public.sales AS sale
                WHERE {timestamp_range_sql("public.sales", "sale.sale_id", "sale.created_at", "created_at")}
            ) AS outstanding_amount,
            (
                SELECT COALESCE(SUM(sale.sale_paid), 0)
                FROM public.sales AS sale
                WHERE {timestamp_range_sql("public.sales", "sale.sale_id", "sale.created_at", "created_at")}
            ) AS paid_amount,
            (
                SELECT COUNT(*)
                FROM public.users AS person
                WHERE person.user_type_id = 3
                  AND {timestamp_range_sql("public.users", "person.user_id", "person.created_at", "created_at")}
            ) AS total_sales_persons,
            (
                SELECT COUNT(*)
                FROM public.users AS person
                WHERE person.user_type_id = 2
                  AND {timestamp_range_sql("public.users", "person.user_id", "person.created_at", "created_at")}
            ) AS total_business_managers,
            (
                SELECT COUNT(*)
                FROM public.products AS product
                WHERE {timestamp_range_sql("public.products", "product.product_id", "product.created_at", "created_at")}
            ) AS total_products
        """
    )

    hot_lead_query = text(
        f"""
        /* hot_lead */
        SELECT l.name, COUNT(s.sale_id) AS completed_sales_count
        FROM public.sales AS s
        JOIN public.leads AS l ON l.lead_id = s.lead_id
        WHERE s.sale_status = 3
          AND {timestamp_range_sql("public.sales", "s.sale_id", "s.created_at", "created_at")}
        GROUP BY l.lead_id, l.name
        ORDER BY completed_sales_count DESC, l.lead_id ASC
        LIMIT 1
        """
    )

    monthly_sales_query = text(
        f"""
        /* monthly_sales */
        WITH months AS (
            SELECT 1 AS month_number, 'Jan' AS month_label UNION ALL
            SELECT 2, 'Feb' UNION ALL SELECT 3, 'Mar' UNION ALL SELECT 4, 'Apr' UNION ALL
            SELECT 5, 'May' UNION ALL SELECT 6, 'Jun' UNION ALL SELECT 7, 'Jul' UNION ALL
            SELECT 8, 'Aug' UNION ALL SELECT 9, 'Sep' UNION ALL SELECT 10, 'Oct' UNION ALL
            SELECT 11, 'Nov' UNION ALL SELECT 12, 'Dec'
        )
        SELECT m.month_label, COUNT(s.sale_id) AS sales_count,
               COALESCE(SUM(s.sale_price), 0) AS revenue
        FROM months m
        LEFT JOIN public.sales s
            ON (
                (
                    {timestamp_calendar_date_sql("public.sales", "s.sale_id", "s.created_at", "created_at")}
                    IS NOT NULL
                    AND EXTRACT(MONTH FROM {timestamp_calendar_date_sql("public.sales", "s.sale_id", "s.created_at", "created_at")}) = m.month_number
                    AND EXTRACT(YEAR FROM {timestamp_calendar_date_sql("public.sales", "s.sale_id", "s.created_at", "created_at")}) = :selected_year
                )
            )
        WHERE m.month_number BETWEEN 1 AND 12
        GROUP BY m.month_number, m.month_label
        ORDER BY m.month_number
        """
    )

    daily_sales_query = text(
        f"""
        /* monthly_sales */
        WITH days AS (
            SELECT generate_series(
                :start_date,
                :end_date - INTERVAL '1 day',
                INTERVAL '1 day'
            )::date AS trend_date
        )
        SELECT TO_CHAR(days.trend_date, 'DD') AS month_label,
               COUNT(s.sale_id) AS sales_count,
               COALESCE(SUM(s.sale_price), 0) AS revenue
        FROM days
        LEFT JOIN public.sales s
            ON {timestamp_calendar_date_sql("public.sales", "s.sale_id", "s.created_at", "created_at")}
               = days.trend_date
        GROUP BY days.trend_date
        ORDER BY days.trend_date
        """
    )

    leads_by_source_query = text(
        f"""
        /* leads_by_source */
        SELECT ms.name AS source_name, COUNT(l.lead_id) AS lead_count
        FROM public.leads l
        LEFT JOIN public.market_sources ms
            ON ms.market_source_id = l.market_source_id
        WHERE {timestamp_range_sql("public.leads", "l.lead_id", "l.created_at", "created_at")}
        GROUP BY ms.market_source_id, ms.name
        ORDER BY lead_count DESC, ms.name ASC
        """
    )

    lead_conversion_query = text(
        f"""
        /* lead_conversion */
        WITH lead_summary AS (
            SELECT
                COUNT(*) AS total_leads,
                COUNT(DISTINCT la.lead_id) AS assigned_leads,
                COUNT(DISTINCT s.lead_id) AS converted_leads
            FROM public.leads l
            LEFT JOIN public.lead_assignments la
                ON la.lead_id = l.lead_id
               AND la.unassigned_at IS NULL
               AND {timestamp_range_sql("public.lead_assignments", "la.id", "la.assigned_at", "assigned_at")}
            LEFT JOIN public.sales s
                ON s.lead_id = l.lead_id
               AND {timestamp_range_sql("public.sales", "s.sale_id", "s.created_at", "created_at")}
            WHERE {timestamp_range_sql("public.leads", "l.lead_id", "l.created_at", "created_at")}
        )
        SELECT *,
               CASE
                   WHEN total_leads = 0 THEN 0
                   ELSE ROUND((converted_leads::numeric / total_leads) * 100, 2)
               END AS conversion_rate
        FROM lead_summary
        """
    )

    sales_by_product_query = text(
        f"""
        /* sales_by_product */
        SELECT p.product_name, COUNT(s.sale_id) AS sales_count,
               COALESCE(SUM(s.sale_price), 0) AS revenue
        FROM public.sales s
        LEFT JOIN public.products p
            ON p.product_id = s.product_id
        WHERE {timestamp_range_sql("public.sales", "s.sale_id", "s.created_at", "created_at")}
        GROUP BY p.product_id, p.product_name
        ORDER BY revenue DESC, sales_count DESC, p.product_name ASC
        LIMIT 10
        """
    )

    payment_status_query = text(
        f"""
        /* payment_status */
        SELECT ps."values" AS payment_label, COUNT(s.sale_id) AS payment_count
        FROM public.sales s
        LEFT JOIN public.payment_status ps
            ON ps.id = s.payment_status
        WHERE {timestamp_range_sql("public.sales", "s.sale_id", "s.created_at", "created_at")}
        GROUP BY ps.id, ps."values"
        ORDER BY payment_count DESC, payment_label ASC
        """
    )

    recent_sales_query = text(
        f"""
        /* recent_sales */
        SELECT s.sale_id, p.product_name,
               CONCAT_WS(' ', sales_user.first_name, sales_user.last_name) AS sales_person,
               s.sale_price AS sale_amount,
               ps."values" AS payment_status,
               ss."values" AS sale_status,
               s.created_at
        FROM public.sales s
        LEFT JOIN public.products p ON p.product_id = s.product_id
        LEFT JOIN public.payment_status ps ON ps.id = s.payment_status
        LEFT JOIN public.sale_status ss ON ss.id = s.sale_status
        LEFT JOIN LATERAL (
            SELECT u.first_name, u.last_name, u.user_id
            FROM public.lead_assignments la
            JOIN public.users u ON u.user_id = la.user_id
            WHERE la.lead_id = s.lead_id
              AND la.unassigned_at IS NULL
            ORDER BY la.assigned_at DESC
            LIMIT 1
        ) sales_user ON TRUE
        WHERE {timestamp_range_sql("public.sales", "s.sale_id", "s.created_at", "created_at")}
        ORDER BY s.created_at DESC, s.sale_id DESC
        LIMIT 8
        """
    )

    recent_leads_query = text(
        f"""
        /* recent_leads */
        SELECT l.lead_id, l.name, l.phone,
               ms.name AS source_name,
               CONCAT_WS(' ', assigned_user.first_name, assigned_user.last_name) AS sales_person,
               CASE
                   WHEN assigned_user.user_id IS NOT NULL THEN 'Assigned'
                   ELSE 'Unassigned'
               END AS lead_status,
               l.created_at
        FROM public.leads l
        LEFT JOIN public.market_sources ms ON ms.market_source_id = l.market_source_id
        LEFT JOIN LATERAL (
            SELECT u.user_id, u.first_name, u.last_name
            FROM public.lead_assignments la
            JOIN public.users u ON u.user_id = la.user_id
            WHERE la.lead_id = l.lead_id
              AND la.unassigned_at IS NULL
            ORDER BY la.assigned_at DESC
            LIMIT 1
        ) assigned_user ON TRUE
        WHERE {timestamp_range_sql("public.leads", "l.lead_id", "l.created_at", "created_at")}
        ORDER BY l.created_at DESC, l.lead_id DESC
        LIMIT 8
        """
    )

    with engine.connect() as connection:
        summary = connection.execute(
            summary_query,
            period_parameters,
        ).mappings().first()
        sales_pipeline = get_sales_pipeline(
            connection,
            start_date=start,
            end_date=end,
        )
        hot_lead = connection.execute(
            hot_lead_query,
            period_parameters,
        ).mappings().first()
        sales_trend_query = daily_sales_query if period == "month" else monthly_sales_query
        sales_trend_parameters = (
            period_parameters
            if period == "month"
            else {"selected_year": year or _default_year_month()[0]}
        )
        monthly_sales = connection.execute(
            sales_trend_query,
            sales_trend_parameters,
        ).mappings().all()
        leads_by_source = connection.execute(
            leads_by_source_query,
            period_parameters,
        ).mappings().all()
        lead_conversion_row = connection.execute(
            lead_conversion_query,
            period_parameters,
        ).mappings().first()
        sales_by_product = connection.execute(
            sales_by_product_query,
            period_parameters,
        ).mappings().all()
        payment_status = connection.execute(
            payment_status_query,
            period_parameters,
        ).mappings().all()
        recent_sales = connection.execute(
            recent_sales_query,
            period_parameters,
        ).mappings().all()
        recent_leads = connection.execute(
            recent_leads_query,
            period_parameters,
        ).mappings().all()
        recent_sales = attach_timestamp_metadata(
            connection,
            "public.sales",
            recent_sales,
            "sale_id",
        )
        recent_leads = attach_timestamp_metadata(
            connection,
            "public.leads",
            recent_leads,
            "lead_id",
        )

    summary_values = dict(summary) if summary else {}
    summary_data = {
        "total_leads": int(summary_values.get("total_leads") or 0),
        "total_sales": int(summary_values.get("total_sales") or 0),
        "total_revenue": _normalize_decimal(summary_values.get("total_revenue")),
        "outstanding_amount": _normalize_decimal(summary_values.get("outstanding_amount")),
        "paid_amount": _normalize_decimal(summary_values.get("paid_amount")),
        "total_sales_persons": int(summary_values.get("total_sales_persons") or 0),
        "total_business_managers": int(summary_values.get("total_business_managers") or 0),
        "total_products": int(summary_values.get("total_products") or 0),
    }

    normalized_hot_lead = _normalize_hot_lead(hot_lead)

    sales_trend = [
        {
            "month_label": row["month_label"],
            "sales_count": int(row["sales_count"] or 0),
            "revenue": _normalize_decimal(row["revenue"]),
        }
        for row in monthly_sales
    ]

    lead_conversion = {
        "total_leads": int((lead_conversion_row or {}).get("total_leads") or 0),
        "assigned_leads": int((lead_conversion_row or {}).get("assigned_leads") or 0),
        "converted_leads": int((lead_conversion_row or {}).get("converted_leads") or 0),
        "conversion_rate": float((lead_conversion_row or {}).get("conversion_rate") or 0.0),
    }

    normalized_leads_by_source = [
        {
            "source_name": row.get("source_name") or "Unassigned",
            "lead_count": int(row.get("lead_count") or 0),
        }
        for row in leads_by_source
    ]

    normalized_sales_by_product = [
        {
            "product_name": row.get("product_name") or "Unknown",
            "sales_count": int(row.get("sales_count") or 0),
            "revenue": _normalize_decimal(row.get("revenue")),
        }
        for row in sales_by_product
    ]

    normalized_payment_status = [
        {
            "payment_label": row.get("payment_label") or "Unknown",
            "payment_count": int(row.get("payment_count") or 0),
        }
        for row in payment_status
    ]

    normalized_recent_sales = [
        {
            "sale_id": int(row.get("sale_id") or 0),
            "product_name": row.get("product_name") or "-",
            "sales_person": row.get("sales_person") or "Unassigned",
            "sale_amount": _normalize_decimal(row.get("sale_amount")),
            "payment_status": row.get("payment_status") or "-",
            "sale_status": row.get("sale_status") or "-",
            "created_at": _normalize_datetime_value(row.get("created_at")),
            "timestamp_metadata": row.get("timestamp_metadata", {}),
        }
        for row in recent_sales
    ]

    normalized_recent_leads = [
        {
            "lead_id": int(row.get("lead_id") or 0),
            "name": row.get("name") or "-",
            "phone": row.get("phone") or "-",
            "source_name": row.get("source_name") or "-",
            "sales_person": row.get("sales_person") or "Unassigned",
            "lead_status": row.get("lead_status") or "Unassigned",
            "created_at": _normalize_datetime_value(row.get("created_at")),
            "timestamp_metadata": row.get("timestamp_metadata", {}),
        }
        for row in recent_leads
    ]

    return {
        "period": {
            "mode": period,
            "year": year or _default_year_month()[0],
            "month": month or (datetime.now(IST).month if period == "month" else None),
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
        },
        "summary": summary_data,
        "sales_pipeline": sales_pipeline,
        "hot_lead": normalized_hot_lead,
        "sales_trend": sales_trend,
        "leads_by_source": normalized_leads_by_source,
        "lead_conversion": lead_conversion,
        "sales_by_product": normalized_sales_by_product,
        "payment_status": normalized_payment_status,
        "recent_sales": normalized_recent_sales,
        "recent_leads": normalized_recent_leads,
    }


@router.get("/dashboard")
def dashboard_endpoint(
    period: str = Query(default="year", pattern="^(month|year)$"),
    month: int | None = Query(default=None, ge=1, le=12),
    year: int | None = Query(default=None, ge=2000, le=2100),
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    """Return admin dashboard analytics derived from the live CRM database."""
    return get_dashboard_data(period=period, month=month, year=year)
