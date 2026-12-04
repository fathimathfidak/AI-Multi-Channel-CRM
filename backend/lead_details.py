"""Role-scoped lead detail and CRM follow-up endpoints."""

from datetime import datetime, timezone
import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, text

from backend.auth import (
    ACTIVE_STATUS,
    SALES_PERSON_USER_TYPE_ID,
    admin_user,
    business_manager_user,
    sales_person_user,
)
from backend.date_time import (
    attach_timestamp_metadata,
    opt_in_utc_timestamp_metadata,
    utc_naive,
    utc_now_naive,
)
from backend.database import (
    engine,
    follow_ups_table,
    follow_up_purpose_table,
    follow_up_status_table,
    follow_up_types_table,
    lead_assignments_table,
    leads_table,
    market_sources_table,
    notification_table,
    priority_table,
    users_table,
)
from backend.follow_up_reminders import REMINDER_TITLE, REMINDER_TYPE
from backend.lead_scoring.v1.service import (
    latest_score,
    log_refresh_failure,
    refresh_lead_safely,
    score_lead,
)


router = APIRouter(tags=["lead-details"])


class LeadUpdate(BaseModel):
    name: str | None = None
    company: str | None = None
    email: str | None = None
    phone: str | None = None
    market_source_id: int | None = None
    campaign_id: str | None = None
    location: str | None = None
    priority_id: int | None = None


class FollowUpInput(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    scheduled_at: datetime
    points_to_discuss: str = Field(default="", max_length=10000)
    summary_of_discussion: str = Field(default="", max_length=10000)


class FollowUpUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    scheduled_at: datetime | None = None
    points_to_discuss: str | None = Field(default=None, max_length=10000)
    summary_of_discussion: str | None = Field(default=None, max_length=10000)
    completed: bool | None = None


class ReassignmentInput(BaseModel):
    salesperson_id: int = Field(gt=0)


def _utc_naive() -> datetime:
    return utc_now_naive()


def _scheduled_at_utc_naive(value: datetime) -> datetime:
    return utc_naive(value)


def _status_ids(connection: Any) -> dict[str, int]:
    rows = connection.execute(
        select(
            follow_up_status_table.c.follow_up_status_id,
            follow_up_status_table.c.name,
        )
    ).mappings().all()
    result: dict[str, int] = {}
    for row in rows:
        result[str(row["name"]).strip().lower()] = int(row["follow_up_status_id"])
    return result


def _status_id(connection: Any, status_name: str) -> int:
    status_ids = _status_ids(connection)
    if status_name in status_ids:
        return status_ids[status_name]
    rows = connection.execute(
        select(follow_up_status_table.c.follow_up_status_id).order_by(
            follow_up_status_table.c.follow_up_status_id
        )
    ).scalars().all()
    if not rows:
        raise HTTPException(500, "Follow-up statuses are not configured")
    if status_name == "completed":
        for row in rows:
            name = connection.execute(
                select(follow_up_status_table.c.name).where(
                    follow_up_status_table.c.follow_up_status_id == row
                )
            ).scalar_one_or_none()
            if name and str(name).strip().lower() == "completed":
                return int(row)
    return int(rows[0])


def _get_or_create_type(connection: Any, title: str) -> int:
    existing = connection.execute(
        select(follow_up_types_table.c.follow_up_type_id).where(
            follow_up_types_table.c.name.ilike(title)
        ).limit(1)
    ).scalar_one_or_none()
    if existing is not None:
        return int(existing)
    result = connection.execute(
        follow_up_types_table.insert().values(name=title)
    )
    return int(result.inserted_primary_key[0])


def _decode_notes(raw: str | None) -> tuple[str, str]:
    if not raw:
        return "", ""
    try:
        value = json.loads(raw)
        if isinstance(value, dict):
            return str(value.get("points_to_discuss", "") or ""), str(
                value.get("summary_of_discussion", "") or ""
            )
    except (json.JSONDecodeError, TypeError):
        pass
    return "", raw


def _encode_notes(points: str, summary: str, manual: bool = True) -> str:
    return json.dumps({
        "points_to_discuss": points,
        "summary_of_discussion": summary,
        "_manual_crm_followup": manual,
    }, ensure_ascii=False)


def _lead_detail(connection: Any, lead_id: int) -> dict[str, Any] | None:
    assigned = users_table.alias("assigned_sales_person")
    row = connection.execute(
        select(
            leads_table.c.lead_id,
            leads_table.c.company,
            leads_table.c.name,
            leads_table.c.email,
            leads_table.c.phone,
            leads_table.c.campaign_id,
            leads_table.c.location,
            leads_table.c.priority_id,
            leads_table.c.market_source_id,
            leads_table.c.created_at,
            leads_table.c.updated_at,
            leads_table.c.assigned_to_salesperson_id,
            market_sources_table.c.name.label("source"),
            priority_table.c.name.label("priority"),
            assigned.c.first_name,
            assigned.c.last_name,
        )
        .select_from(
            leads_table
            .outerjoin(
                market_sources_table,
                leads_table.c.market_source_id
                == market_sources_table.c.market_source_id,
            )
            .outerjoin(
                priority_table,
                leads_table.c.priority_id == priority_table.c.priority_id,
            )
            .outerjoin(
                assigned,
                leads_table.c.assigned_to_salesperson_id == assigned.c.user_id,
            )
        )
        .where(leads_table.c.lead_id == lead_id)
    ).mappings().first()
    if row is None:
        return None
    result = dict(row)
    result = attach_timestamp_metadata(
        connection,
        "public.leads",
        [result],
        "lead_id",
    )[0]
    result["assigned_to_name"] = " ".join(
        part for part in (
            result.pop("first_name", None),
            result.pop("last_name", None),
        ) if part
    ) or None
    return result


def _current_lead_score(connection: Any, lead_id: int) -> dict[str, Any]:
    try:
        with connection.begin_nested():
            score = latest_score(connection, lead_id)
            queued_at = connection.execute(
                text(
                    """
                    SELECT queued_at
                    FROM public.lead_scoring_refresh_queue
                    WHERE lead_id = :lead_id
                    FOR UPDATE
                    """
                ),
                {"lead_id": lead_id},
            ).scalar_one_or_none()
            if queued_at is not None or score is None:
                score_lead(connection, lead_id)
                if queued_at is not None:
                    connection.execute(
                        text(
                            """
                            DELETE FROM public.lead_scoring_refresh_queue
                            WHERE lead_id = :lead_id
                              AND queued_at = :queued_at
                            """
                        ),
                        {"lead_id": lead_id, "queued_at": queued_at},
                    )
                score = latest_score(connection, lead_id)
            return score or {
                "ai_lead_score": None,
                "ai_lead_classification": None,
            }
    except Exception as error:
        log_refresh_failure(error, lead_id=lead_id)
        return {
            "ai_lead_score": None,
            "ai_lead_classification": None,
        }


def _require_salesperson_ownership(
    connection: Any, lead_id: int, salesperson_id: int
) -> None:
    owned = connection.execute(
        select(lead_assignments_table.c.id).where(
            lead_assignments_table.c.lead_id == lead_id,
            lead_assignments_table.c.user_id == salesperson_id,
            lead_assignments_table.c.unassigned_at.is_(None),
        ).limit(1)
    ).first()
    if owned is None:
        raise HTTPException(403, "Lead is not assigned to this salesperson")


def _lock_intro_followup_creation(connection: Any, lead_id: int) -> None:
    connection.execute(
        text("SELECT pg_advisory_xact_lock(:namespace, :key)"),
        {"namespace": 20261127, "key": lead_id},
    )


def _lead_followup_purpose_id(connection: Any) -> int:
    purpose_id = connection.execute(
        select(follow_up_purpose_table.c.follow_up_purpose_id).where(
            follow_up_purpose_table.c.name.ilike("New Enquiry")
        ).limit(1)
    ).scalar_one_or_none()
    if purpose_id is None:
        raise HTTPException(
            status_code=500,
            detail="The New Enquiry follow-up purpose is not configured",
        )
    return int(purpose_id)


def _ensure_intro_followup(
    connection: Any,
    lead_id: int,
    creator_id: int,
) -> None:
    _lock_intro_followup_creation(connection, lead_id)
    purpose_id = _lead_followup_purpose_id(connection)
    status_ids = _status_ids(connection)
    intro = connection.execute(
        select(follow_up_types_table.c.follow_up_type_id).where(
            follow_up_types_table.c.name.ilike("Introduction Call")
        ).limit(1)
    ).scalar_one_or_none()
    if intro is None:
        connection.execute(
            text("SELECT pg_advisory_xact_lock(:namespace, :key)"),
            {"namespace": 20261126, "key": 0},
        )
        intro = connection.execute(
            select(follow_up_types_table.c.follow_up_type_id).where(
                follow_up_types_table.c.name.ilike("Introduction Call")
            ).limit(1)
        ).scalar_one_or_none()
    if intro is None:
        intro_result = connection.execute(
            follow_up_types_table.insert().values(name="Introduction Call")
        )
        intro = int(intro_result.inserted_primary_key[0])
    pending_id = status_ids.get("pending")
    if pending_id is None:
        pending_id = _status_id(connection, "pending")
    duplicate = connection.execute(
        select(follow_ups_table.c.follow_id).where(
            follow_ups_table.c.f_lead_id == lead_id,
            follow_ups_table.c.f_type == intro,
        ).limit(1)
    ).first()
    if duplicate is not None:
        return
    opt_in_utc_timestamp_metadata(connection)
    connection.execute(
        follow_ups_table.insert().values(
            f_lead_id=lead_id,
            f_datetime=_utc_naive(),
            f_type=int(intro),
            f_status=int(pending_id),
            f_notes=_encode_notes("", "", manual=False),
            f_next_datetime=None,
            f_purpose=purpose_id,
            created_by=creator_id,
            f_created_at=_utc_naive(),
        )
    )


def _followup_response(connection: Any, row: Any) -> dict[str, Any]:
    scheduled = row["scheduled_at"]
    status_name = str(row["status_name"]).strip().lower()
    is_completed = status_name == "completed"
    if not is_completed:
        status_name = "overdue" if scheduled < _utc_naive() else "pending"
    points, summary = _decode_notes(row["f_notes"])
    response = {
        "follow_id": int(row["follow_id"]),
        "title": row["title"],
        "scheduled_at": scheduled,
        "points_to_discuss": points,
        "summary_of_discussion": summary,
        "status": "Completed" if is_completed else status_name.title(),
        "completed": is_completed,
        "created_at": row["created_at"],
    }
    return attach_timestamp_metadata(
        connection,
        "public.follow_ups",
        [response],
        "follow_id",
        {
            "scheduled_at": ("f_datetime", "f_next_datetime"),
            "created_at": ("f_created_at",),
        },
    )[0]


def _followups(connection: Any, lead_id: int) -> list[dict[str, Any]]:
    rows = connection.execute(
        select(
            follow_ups_table.c.follow_id,
            follow_ups_table.c.f_datetime,
            follow_ups_table.c.f_next_datetime,
            follow_ups_table.c.f_notes,
            follow_ups_table.c.f_created_at.label("created_at"),
            follow_up_types_table.c.name.label("title"),
            follow_up_status_table.c.name.label("status_name"),
        )
        .select_from(
            follow_ups_table
            .outerjoin(
                follow_up_types_table,
                follow_ups_table.c.f_type == follow_up_types_table.c.follow_up_type_id,
            )
            .outerjoin(
                follow_up_status_table,
                follow_ups_table.c.f_status == follow_up_status_table.c.follow_up_status_id,
            )
        )
        .where(follow_ups_table.c.f_lead_id == lead_id)
        .order_by(follow_ups_table.c.f_created_at.desc(), follow_ups_table.c.follow_id.desc())
    ).mappings().all()
    result = []
    for row in rows:
        data = dict(row)
        data["scheduled_at"] = data["f_next_datetime"] or data["f_datetime"]
        result.append(_followup_response(connection, data))
    return result


@router.get("/admin/leads/{lead_id}/details")
def admin_lead_details(
    lead_id: int,
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    with engine.begin() as connection:
        lead = _lead_detail(connection, lead_id)
        if lead is None:
            raise HTTPException(404, "Lead not found")
        lead.update(_current_lead_score(connection, lead_id))
        _ensure_intro_followup(connection, lead_id, int(user["user_id"]))
        followups = _followups(connection, lead_id)
    return {"lead": lead, "followups": followups}


@router.patch("/admin/leads/{lead_id}/assignment")
def reassign_lead(
    lead_id: int,
    changes: ReassignmentInput,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    with engine.begin() as connection:
        opt_in_utc_timestamp_metadata(connection)
        lead = connection.execute(
            select(leads_table.c.lead_id).where(leads_table.c.lead_id == lead_id)
        ).first()
        if lead is None:
            raise HTTPException(404, "Lead not found")
        salesperson = connection.execute(
            select(users_table.c.user_id).where(
                users_table.c.user_id == changes.salesperson_id,
                users_table.c.user_type_id == SALES_PERSON_USER_TYPE_ID,
                users_table.c.status == ACTIVE_STATUS,
            )
        ).first()
        if salesperson is None:
            raise HTTPException(422, "Invalid active salesperson")
        current = connection.execute(
            select(
                lead_assignments_table.c.id,
                lead_assignments_table.c.user_id,
            ).where(
                lead_assignments_table.c.lead_id == lead_id,
                lead_assignments_table.c.unassigned_at.is_(None),
            ).order_by(
                lead_assignments_table.c.assigned_at.desc().nulls_last(),
                lead_assignments_table.c.id.desc(),
            ).limit(1)
        ).first()
        if current is not None and current.user_id == changes.salesperson_id:
            return {"lead_id": lead_id, "salesperson_id": changes.salesperson_id}
        now = _utc_naive()
        if current is not None:
            connection.execute(
                lead_assignments_table.update().where(
                    lead_assignments_table.c.id == current.id
                ).values(unassigned_at=now)
            )
        assignment_id = int(connection.execute(
            text("SELECT nextval('public.lead_assignments_id_seq')")
        ).scalar_one())
        connection.execute(
            lead_assignments_table.insert().values(
                id=assignment_id,
                lead_id=lead_id,
                user_id=changes.salesperson_id,
                assigned_type_id=2,
                assigned_at=now,
                unassigned_at=None,
            )
        )
        connection.execute(
            leads_table.update().where(leads_table.c.lead_id == lead_id).values(
                assigned_to_salesperson_id=changes.salesperson_id,
                updated_at=now,
            )
        )
        connection.execute(
            notification_table.insert().values(
                sales_person_id=changes.salesperson_id,
                lead_id=lead_id,
                type=1,
                title="Lead Reassigned",
                message="A lead has been reassigned to you.",
                is_read=False,
                read_at=None,
                created_datetime=now,
            )
        )
    return {"lead_id": lead_id, "salesperson_id": changes.salesperson_id}


@router.patch("/admin/leads/{lead_id}/details")
def update_admin_lead_details(
    lead_id: int,
    changes: LeadUpdate,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    values = changes.model_dump(exclude_unset=True)
    values["updated_at"] = _utc_naive()
    with engine.begin() as connection:
        opt_in_utc_timestamp_metadata(connection)
        result = connection.execute(
            leads_table.update().where(leads_table.c.lead_id == lead_id).values(**values)
        )
        if result.rowcount != 1:
            raise HTTPException(404, "Lead not found")
    if "market_source_id" in values:
        refresh_lead_safely(lead_id)
    return {"lead_id": lead_id}


@router.get("/staff/sales-person/leads/{lead_id}/details")
def salesperson_lead_details(
    lead_id: int,
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, Any]:
    with engine.begin() as connection:
        _require_salesperson_ownership(connection, lead_id, int(user["user_id"]))
        lead = _lead_detail(connection, lead_id)
        if lead is None:
            raise HTTPException(404, "Lead not found")
        lead.update(_current_lead_score(connection, lead_id))
        lead.pop("assigned_to_salesperson_id", None)
        lead.pop("assigned_to_name", None)
        _ensure_intro_followup(
            connection,
            lead_id,
            int(user["user_id"]),
        )
        followups = _followups(connection, lead_id)
    return {"lead": lead, "followups": followups}


@router.patch("/staff/sales-person/leads/{lead_id}/details")
def update_salesperson_lead_details(
    lead_id: int,
    changes: LeadUpdate,
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, Any]:
    values = changes.model_dump(exclude_unset=True)
    values["updated_at"] = _utc_naive()
    with engine.begin() as connection:
        opt_in_utc_timestamp_metadata(connection)
        _require_salesperson_ownership(connection, lead_id, int(user["user_id"]))
        result = connection.execute(
            leads_table.update().where(leads_table.c.lead_id == lead_id).values(**values)
        )
        if result.rowcount != 1:
            raise HTTPException(404, "Lead not found")
    if "market_source_id" in values:
        refresh_lead_safely(lead_id)
    return {"lead_id": lead_id}


def _create_followup(
    lead_id: int,
    data: FollowUpInput,
    user_id: int,
    admin: bool,
) -> dict[str, Any]:
    with engine.begin() as connection:
        opt_in_utc_timestamp_metadata(connection)
        if not admin:
            _require_salesperson_ownership(connection, lead_id, user_id)
        elif connection.execute(
            select(leads_table.c.lead_id).where(leads_table.c.lead_id == lead_id)
        ).first() is None:
            raise HTTPException(404, "Lead not found")
        scheduled = _scheduled_at_utc_naive(data.scheduled_at)
        status_name = "overdue" if scheduled < _utc_naive() else "pending"
        type_id = _get_or_create_type(connection, data.title)
        status_id = _status_id(connection, status_name)
        purpose_id = _lead_followup_purpose_id(connection)
        result = connection.execute(
            follow_ups_table.insert().values(
                f_lead_id=lead_id,
                f_datetime=scheduled,
                f_type=type_id,
                f_status=status_id,
                f_notes=_encode_notes(data.points_to_discuss, data.summary_of_discussion, True),
                f_next_datetime=None,
                f_purpose=purpose_id,
                created_by=user_id,
                f_created_at=_utc_naive(),
            )
        )
        follow_id = int(result.inserted_primary_key[0])
        row = connection.execute(
            select(
                follow_ups_table.c.follow_id,
                follow_ups_table.c.f_datetime,
                follow_ups_table.c.f_next_datetime,
                follow_ups_table.c.f_notes,
                follow_ups_table.c.f_created_at.label("created_at"),
                follow_up_types_table.c.name.label("title"),
                follow_up_status_table.c.name.label("status_name"),
            )
            .select_from(
                follow_ups_table
                .outerjoin(follow_up_types_table, follow_ups_table.c.f_type == follow_up_types_table.c.follow_up_type_id)
                .outerjoin(follow_up_status_table, follow_ups_table.c.f_status == follow_up_status_table.c.follow_up_status_id)
            )
            .where(follow_ups_table.c.follow_id == follow_id)
        ).mappings().one()
        response = dict(row)
        response["scheduled_at"] = response["f_next_datetime"] or response["f_datetime"]
        response = _followup_response(connection, response)
    refresh_lead_safely(lead_id)
    return response


@router.post("/admin/leads/{lead_id}/follow-ups", status_code=201)
def admin_create_followup(
    lead_id: int,
    data: FollowUpInput,
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    return _create_followup(lead_id, data, int(user["user_id"]), True)


@router.post("/staff/sales-person/leads/{lead_id}/follow-ups", status_code=201)
def salesperson_create_followup(
    lead_id: int,
    data: FollowUpInput,
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, Any]:
    return _create_followup(lead_id, data, int(user["user_id"]), False)


def _update_followup(
    lead_id: int,
    follow_id: int,
    data: FollowUpUpdate,
    user_id: int,
    admin: bool,
) -> dict[str, Any]:
    with engine.begin() as connection:
        opt_in_utc_timestamp_metadata(connection)
        if not admin:
            _require_salesperson_ownership(connection, lead_id, user_id)
        current = connection.execute(
            select(
                follow_ups_table.c.follow_id,
                follow_ups_table.c.f_datetime,
                follow_ups_table.c.f_next_datetime,
                follow_ups_table.c.f_notes,
                follow_ups_table.c.f_type,
            ).where(
                follow_ups_table.c.follow_id == follow_id,
                follow_ups_table.c.f_lead_id == lead_id,
            )
        ).mappings().first()
        if current is None:
            raise HTTPException(404, "Follow-up not found")
        values: dict[str, Any] = {}
        old_points, old_summary = _decode_notes(current["f_notes"])
        points = data.points_to_discuss if data.points_to_discuss is not None else old_points
        summary = data.summary_of_discussion if data.summary_of_discussion is not None else old_summary
        manual = True
        scheduled_changed = data.scheduled_at is not None
        if data.title is not None:
            values["f_type"] = _get_or_create_type(connection, data.title)
        if data.scheduled_at is not None:
            scheduled = _scheduled_at_utc_naive(data.scheduled_at)
            values["f_next_datetime"] = scheduled
        current_status = connection.execute(
            select(follow_up_status_table.c.name).select_from(
                follow_ups_table.join(
                    follow_up_status_table,
                    follow_ups_table.c.f_status == follow_up_status_table.c.follow_up_status_id,
                )
            ).where(follow_ups_table.c.follow_id == follow_id)
        ).scalar_one_or_none()
        is_completed = str(current_status).strip().lower() == "completed"
        if data.completed is not None:
            is_completed = data.completed
        scheduled = values.get(
            "f_next_datetime",
            current["f_next_datetime"] or current["f_datetime"],
        )
        if is_completed:
            status_name = "completed"
        else:
            status_name = "overdue" if scheduled < _utc_naive() else "pending"
        values["f_status"] = _status_id(connection, status_name)
        values["f_notes"] = _encode_notes(points, summary, manual)
        if scheduled_changed or is_completed:
            connection.execute(delete(notification_table).where(
                notification_table.c.follow_up_id == follow_id,
                notification_table.c.type == REMINDER_TYPE,
                notification_table.c.title == REMINDER_TITLE,
            ))
        connection.execute(
            follow_ups_table.update().where(
                follow_ups_table.c.follow_id == follow_id
            ).values(**values)
        )
        row = connection.execute(
            select(
                follow_ups_table.c.follow_id,
                follow_ups_table.c.f_datetime,
                follow_ups_table.c.f_next_datetime,
                follow_ups_table.c.f_notes,
                follow_ups_table.c.f_created_at.label("created_at"),
                follow_up_types_table.c.name.label("title"),
                follow_up_status_table.c.name.label("status_name"),
            )
            .select_from(
                follow_ups_table
                .outerjoin(follow_up_types_table, follow_ups_table.c.f_type == follow_up_types_table.c.follow_up_type_id)
                .outerjoin(follow_up_status_table, follow_ups_table.c.f_status == follow_up_status_table.c.follow_up_status_id)
            )
            .where(follow_ups_table.c.follow_id == follow_id)
        ).mappings().one()
        response = dict(row)
        response["scheduled_at"] = response["f_next_datetime"] or response["f_datetime"]
        response = _followup_response(connection, response)
    refresh_lead_safely(lead_id)
    return response


@router.patch("/admin/leads/{lead_id}/follow-ups/{follow_id}")
def admin_update_followup(
    lead_id: int,
    follow_id: int,
    data: FollowUpUpdate,
    user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    return _update_followup(lead_id, follow_id, data, int(user["user_id"]), True)


@router.patch("/staff/sales-person/leads/{lead_id}/follow-ups/{follow_id}")
def salesperson_update_followup(
    lead_id: int,
    follow_id: int,
    data: FollowUpUpdate,
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, Any]:
    return _update_followup(lead_id, follow_id, data, int(user["user_id"]), False)
