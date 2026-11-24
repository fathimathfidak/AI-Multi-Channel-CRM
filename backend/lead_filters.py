"""Shared database filters for lead list endpoints."""

from datetime import date, datetime, time

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.sql.elements import ColumnElement

from backend.database import leads_table


def build_lead_filter_conditions(
    *,
    search: str | None = None,
    market_source_id: int | None = None,
    priority_id: int | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
) -> list[ColumnElement[bool]]:
    """Build the common, database-side lead list filters."""
    if from_date is not None and to_date is not None and from_date > to_date:
        raise HTTPException(
            status_code=422,
            detail="From date must be on or before to date.",
        )

    conditions: list[ColumnElement[bool]] = []
    normalized_search = search.strip() if search else ""
    if normalized_search:
        escaped_search = normalized_search.replace("\\", "\\\\")
        escaped_search = escaped_search.replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped_search}%"
        conditions.append(or_(
            leads_table.c.name.ilike(pattern, escape="\\"),
            leads_table.c.phone.ilike(pattern, escape="\\"),
            leads_table.c.email.ilike(pattern, escape="\\"),
            leads_table.c.company.ilike(pattern, escape="\\"),
        ))

    if market_source_id is not None:
        conditions.append(
            leads_table.c.market_source_id == market_source_id
        )
    if priority_id is not None:
        conditions.append(leads_table.c.priority_id == priority_id)
    if from_date is not None:
        conditions.append(
            leads_table.c.created_at
            >= datetime.combine(from_date, time.min)
        )
    if to_date is not None:
        conditions.append(
            leads_table.c.created_at
            <= datetime.combine(to_date, time.max)
        )

    return conditions
