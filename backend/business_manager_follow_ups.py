"""Business Manager Follow-Up creation routes."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import insert, select

from backend.auth import business_manager_user
from backend.database import (
    business_manager_assignments_table,
    follow_up_purpose_table,
    follow_up_status_table,
    follow_up_types_table,
    follow_ups_table,
    lead_assignments_table,
    leads_table,
    engine,
    notification_table,
    users_table,
)


router = APIRouter(prefix="/business-manager/follow-ups",
                   tags=["business-manager-follow-ups"])


class FollowUpInput(BaseModel):
    lead_ids: list[int] = Field(min_length=1)
    f_datetime: datetime
    f_type: int
    f_status: int
    f_notes: str | None = None
    f_next_datetime: datetime | None = None
    f_purpose: int


def _eligible_leads_statement(manager_id: int):
    return (
        select(
            leads_table,
            lead_assignments_table.c.user_id.label("sales_person_id"),
            users_table.c.first_name.label("sales_person_first_name"),
            users_table.c.last_name.label("sales_person_last_name"),
        )
        .select_from(
            business_manager_assignments_table
            .join(
                lead_assignments_table,
                business_manager_assignments_table.c.sales_person_id
                == lead_assignments_table.c.user_id,
            )
            .join(
                leads_table,
                lead_assignments_table.c.lead_id == leads_table.c.lead_id)
            .join(
                users_table,
                lead_assignments_table.c.user_id == users_table.c.user_id)
        )
        .where(
            business_manager_assignments_table.c.business_manager_id
            == manager_id,
            business_manager_assignments_table.c.unassigned_at.is_(None),
            lead_assignments_table.c.unassigned_at.is_(None),
            users_table.c.user_type_id == 3,
            users_table.c.status == 1,
        )
        .distinct(leads_table.c.lead_id)
        .order_by(leads_table.c.lead_id, leads_table.c.created_at.desc())
    )


def _lead_response(row: Any) -> dict[str, Any]:
    return {
        "lead_id": row["lead_id"],
        "company": row["company"],
        "name": row["name"],
        "email": row["email"],
        "phone": row["phone"],
        "sales_person_id": row["sales_person_id"],
        "sales_person_name": " ".join(
            part for part in (
                row["sales_person_first_name"],
                row["sales_person_last_name"],
            ) if part
        ),
    }


def _follow_up_list_statement(manager_id: int):
    return (
        select(
            follow_ups_table.c.follow_id,
            follow_ups_table.c.f_lead_id.label("lead_id"),
            leads_table.c.name.label("lead_name"),
            lead_assignments_table.c.user_id.label("sales_person_id"),
            users_table.c.first_name.label("sales_person_first_name"),
            users_table.c.last_name.label("sales_person_last_name"),
            follow_ups_table.c.f_datetime,
            follow_up_types_table.c.name.label("follow_up_type_name"),
            follow_up_status_table.c.name.label("status_name"),
            follow_up_purpose_table.c.name.label("purpose_name"),
            follow_ups_table.c.f_notes.label("notes"),
            follow_ups_table.c.f_next_datetime.label("next_datetime"),
            follow_ups_table.c.created_by,
            follow_ups_table.c.f_created_at.label("created_at"),
        )
        .select_from(
            follow_ups_table
            .join(leads_table,
                  follow_ups_table.c.f_lead_id == leads_table.c.lead_id)
            .join(follow_up_types_table,
                  follow_ups_table.c.f_type
                  == follow_up_types_table.c.follow_up_type_id)
            .join(follow_up_status_table,
                  follow_ups_table.c.f_status
                  == follow_up_status_table.c.follow_up_status_id)
            .join(follow_up_purpose_table,
                  follow_ups_table.c.f_purpose
                  == follow_up_purpose_table.c.follow_up_purpose_id)
            .join(lead_assignments_table,
                  follow_ups_table.c.f_lead_id
                  == lead_assignments_table.c.lead_id)
            .join(users_table,
                  lead_assignments_table.c.user_id == users_table.c.user_id)
        )
        .where(
            follow_ups_table.c.created_by == manager_id,
            lead_assignments_table.c.unassigned_at.is_(None),
            users_table.c.user_type_id == 3,
            users_table.c.status == 1,
        )
        .order_by(follow_ups_table.c.f_datetime.desc(),
                  follow_ups_table.c.follow_id.desc())
    )


def _follow_up_response(row: Any) -> dict[str, Any]:
    return {
        "follow_id": row["follow_id"],
        "lead_id": row["lead_id"],
        "lead_name": row["lead_name"],
        "sales_person_name": " ".join(
            part for part in (
                row["sales_person_first_name"],
                row["sales_person_last_name"],
            ) if part
        ),
        "f_datetime": row["f_datetime"],
        "follow_up_type_name": row["follow_up_type_name"],
        "status_name": row["status_name"],
        "purpose_name": row["purpose_name"],
        "notes": row["notes"],
        "next_datetime": row["next_datetime"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
    }


@router.get("")
def list_follow_ups(
    user: dict[str, Any] = Depends(business_manager_user),
) -> dict[str, list[dict[str, Any]]]:
    with engine.connect() as connection:
        rows = connection.execute(_follow_up_list_statement(
            user["user_id"])).mappings().all()
    return {"follow_ups": [_follow_up_response(row) for row in rows]}


@router.get("/options")
def follow_up_options(
    user: dict[str, Any] = Depends(business_manager_user),
) -> dict[str, list[dict[str, Any]]]:
    with engine.connect() as connection:
        leads = connection.execute(_eligible_leads_statement(
            user["user_id"])).mappings().all()
        types = connection.execute(select(follow_up_types_table).order_by(
            follow_up_types_table.c.follow_up_type_id)).mappings().all()
        statuses = connection.execute(select(follow_up_status_table).order_by(
            follow_up_status_table.c.follow_up_status_id)).mappings().all()
        purposes = connection.execute(select(follow_up_purpose_table).order_by(
            follow_up_purpose_table.c.follow_up_purpose_id)).mappings().all()
    return {
        "leads": [_lead_response(row) for row in leads],
        "types": [dict(row) for row in types],
        "statuses": [dict(row) for row in statuses],
        "purposes": [dict(row) for row in purposes],
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_follow_ups(
    follow_up: FollowUpInput,
    user: dict[str, Any] = Depends(business_manager_user),
) -> dict[str, int]:
    if len(set(follow_up.lead_ids)) != len(follow_up.lead_ids):
        raise HTTPException(
            status_code=422, detail="Lead selection contains duplicates")

    with engine.begin() as connection:
        eligible_rows = connection.execute(
            _eligible_leads_statement(user["user_id"])
        ).mappings().all()
        eligible = {row["lead_id"]: row["sales_person_id"]
                    for row in eligible_rows}
        if not set(follow_up.lead_ids).issubset(eligible):
            raise HTTPException(
                status_code=403,
                detail=(
                    "You can only create follow-ups for your assigned leads"
                ),
            )
        for column, value, label in (
            (
                follow_up_types_table.c.follow_up_type_id,
                follow_up.f_type,
                "type",
            ),
            (
                follow_up_status_table.c.follow_up_status_id,
                follow_up.f_status,
                "status",
            ),
            (
                follow_up_purpose_table.c.follow_up_purpose_id,
                follow_up.f_purpose,
                "purpose",
            ),
        ):
            if connection.execute(
                select(column).where(column == value)
            ).first() is None:
                raise HTTPException(
                    status_code=422, detail=f"Invalid follow-up {label}")

        for lead_id in follow_up.lead_ids:
            connection.execute(insert(follow_ups_table).values(
                f_lead_id=lead_id,
                f_datetime=follow_up.f_datetime,
                f_type=follow_up.f_type,
                f_status=follow_up.f_status,
                f_notes=follow_up.f_notes,
                f_next_datetime=follow_up.f_next_datetime,
                f_purpose=follow_up.f_purpose,
                created_by=user["user_id"],
            ))
            connection.execute(insert(notification_table).values(
                sales_person_id=eligible[lead_id],
                lead_id=lead_id,
                task_id=None,
                type=2,
                title="New Follow-Up Assigned",
                message="You have a new follow-up assigned to you.",
                is_read=False,
                read_at=None,
                created_datetime=follow_up.f_datetime,
            ))
    return {"created": len(follow_up.lead_ids)}
