"""Sales Person task, completion, and task-notification endpoints."""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import aliased

from backend.auth import sales_person_user
from backend.database import (
    engine,
    follow_up_purpose_table,
    follow_up_status_table,
    follow_up_types_table,
    follow_ups_table,
    lead_assignments_table,
    leads_table,
    notification_table,
    priority_table,
    task_types_table,
    tasks_table,
    users_table,
)
from backend.tasks import _assigned_to_name


router = APIRouter(prefix="/sales-person", tags=["sales-person-tasks"])


class TaskStatusInput(BaseModel):
    status: int = Field(ge=0, le=1)


def _task_statement(
    task_id: int | None = None,
    sales_person_id: int | None = None,
):
    statement = (
        select(
            tasks_table,
            task_types_table.c.name.label("task_type_name"),
            priority_table.c.name.label("priority_name"),
        )
        .select_from(
            tasks_table
            .join(task_types_table,
                  tasks_table.c.task_type == task_types_table.c.task_type_id)
            .join(priority_table,
                  tasks_table.c.priority == priority_table.c.priority_id)
        )
    )
    if task_id is not None:
        statement = statement.where(tasks_table.c.task_id == task_id)
    if sales_person_id is not None:
        statement = statement.where(
            tasks_table.c.assigned_to.contains([sales_person_id]))
    return statement.order_by(tasks_table.c.created_at.desc())


def _task_response(connection: Any, row: Any) -> dict[str, Any]:
    assigned_to = list(row["assigned_to"])
    return {
        "task_id": row["task_id"],
        "title": row["title"],
        "description": row["description"],
        "task_type": row["task_type"],
        "task_type_name": row["task_type_name"],
        "priority": row["priority"],
        "priority_name": row["priority_name"],
        "status": row["status"],
        "created_at": row["created_at"],
        "completed_at": row["completed_at"],
        "assigned_to_name": _assigned_to_name(connection, assigned_to),
    }


def _notification_response(row: Any) -> dict[str, Any]:
    response = {
        "notification_id": row["n_id"],
        "type": row["type"],
        "lead_id": row["lead_id"],
        "task_id": row["task_id"],
        "title": row["title"],
        "message": row["message"],
        "created_at": row["created_datetime"],
        "is_read": row["is_read"],
    }
    if "follow_up_id" in row:
        response["follow_up_id"] = row["follow_up_id"]
    return response


def _follow_up_statement(sales_person_id: int):
    return (
        select(
            follow_ups_table,
            follow_up_types_table.c.name.label("type_name"),
            follow_up_status_table.c.name.label("status_name"),
            follow_up_purpose_table.c.name.label("purpose_name"),
            leads_table.c.name.label("lead_name"),
            leads_table.c.company,
        )
        .select_from(
            follow_ups_table
            .join(
                leads_table,
                follow_ups_table.c.f_lead_id == leads_table.c.lead_id)
            .join(
                lead_assignments_table,
                lead_assignments_table.c.lead_id == leads_table.c.lead_id)
            .join(
                follow_up_types_table,
                follow_ups_table.c.f_type
                == follow_up_types_table.c.follow_up_type_id)
            .join(
                follow_up_status_table,
                follow_ups_table.c.f_status
                == follow_up_status_table.c.follow_up_status_id)
            .join(
                follow_up_purpose_table,
                follow_ups_table.c.f_purpose
                == follow_up_purpose_table.c.follow_up_purpose_id)
        )
        .where(
            lead_assignments_table.c.user_id == sales_person_id,
            lead_assignments_table.c.unassigned_at.is_(None),
        )
        .order_by(follow_ups_table.c.f_datetime.asc())
    )


def _follow_up_detail_statement(follow_id: int, sales_person_id: int):
    creator = aliased(users_table, name="follow_up_creator")
    assigned_sales_person = aliased(users_table, name="assigned_sales_person")
    return (
        select(
            follow_ups_table.c.follow_id,
            follow_ups_table.c.f_lead_id.label("lead_id"),
            leads_table.c.name.label("lead_name"),
            leads_table.c.email.label("lead_email"),
            leads_table.c.phone.label("lead_phone"),
            assigned_sales_person.c.user_id.label("sales_person_id"),
            assigned_sales_person.c.first_name.label(
                "sales_person_first_name"),
            assigned_sales_person.c.last_name.label("sales_person_last_name"),
            assigned_sales_person.c.email.label("sales_person_email"),
            follow_ups_table.c.f_datetime,
            follow_ups_table.c.f_next_datetime,
            follow_up_types_table.c.name.label("type_name"),
            follow_up_status_table.c.name.label("status_name"),
            follow_up_purpose_table.c.name.label("purpose_name"),
            follow_ups_table.c.f_notes,
            follow_ups_table.c.created_by,
            follow_ups_table.c.f_created_at.label("created_at"),
            creator.c.first_name.label("creator_first_name"),
            creator.c.last_name.label("creator_last_name"),
            creator.c.email.label("creator_email"),
        )
        .select_from(
            follow_ups_table
            .join(
                leads_table,
                follow_ups_table.c.f_lead_id == leads_table.c.lead_id)
            .join(
                lead_assignments_table,
                (lead_assignments_table.c.lead_id
                 == follow_ups_table.c.f_lead_id)
                & lead_assignments_table.c.unassigned_at.is_(None),
            )
            .join(
                assigned_sales_person,
                (assigned_sales_person.c.user_id
                 == lead_assignments_table.c.user_id)
                & (assigned_sales_person.c.user_type_id == 3)
                & (assigned_sales_person.c.status == 1),
            )
            .join(
                follow_up_types_table,
                follow_ups_table.c.f_type
                == follow_up_types_table.c.follow_up_type_id)
            .join(
                follow_up_status_table,
                follow_ups_table.c.f_status
                == follow_up_status_table.c.follow_up_status_id)
            .join(
                follow_up_purpose_table,
                follow_ups_table.c.f_purpose
                == follow_up_purpose_table.c.follow_up_purpose_id)
            .outerjoin(creator,
                       follow_ups_table.c.created_by == creator.c.user_id)
        )
        .where(
            follow_ups_table.c.follow_id == follow_id,
            assigned_sales_person.c.user_id == sales_person_id,
        )
    )


def _follow_up_detail_response(row: Any) -> dict[str, Any]:
    sales_person_name = " ".join(
        part for part in (
            row["sales_person_first_name"],
            row["sales_person_last_name"],
        ) if part
    )
    creator_name = " ".join(
        part for part in (
            row["creator_first_name"],
            row["creator_last_name"],
        ) if part
    )
    return {
        "follow_id": row["follow_id"],
        "lead_id": row["lead_id"],
        "lead_name": row["lead_name"],
        "lead_email": row["lead_email"],
        "lead_phone": row["lead_phone"],
        "sales_person_id": row["sales_person_id"],
        "sales_person_name": sales_person_name,
        "sales_person_email": row["sales_person_email"],
        "f_datetime": row["f_datetime"],
        "f_next_datetime": row["f_next_datetime"],
        "type_name": row["type_name"],
        "status_name": row["status_name"],
        "purpose_name": row["purpose_name"],
        "f_notes": row["f_notes"],
        "created_by": row["created_by"],
        "created_by_name": creator_name,
        "created_by_email": row["creator_email"],
        "created_at": row["created_at"],
    }


@router.get("/tasks")
def list_tasks(
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, list[dict[str, Any]]]:
    with engine.connect() as connection:
        rows = connection.execute(_task_statement(
            sales_person_id=user["user_id"])).mappings().all()
        return {"tasks": [_task_response(connection, row) for row in rows]}


@router.get("/follow-ups")
def list_follow_ups(
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, list[dict[str, Any]]]:
    with engine.connect() as connection:
        rows = connection.execute(_follow_up_statement(
            user["user_id"])).mappings().all()
    return {"follow_ups": [dict(row) for row in rows]}


@router.get("/follow-ups/{follow_id}")
def get_follow_up(
    follow_id: int,
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, Any]:
    with engine.connect() as connection:
        row = connection.execute(_follow_up_detail_statement(
            follow_id, user["user_id"])).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Follow-Up not found")
    return {"follow_up": _follow_up_detail_response(row)}


@router.get("/tasks/{task_id}")
def get_task(
    task_id: int,
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, Any]:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with engine.begin() as connection:
        row = connection.execute(_task_statement(
            task_id, user["user_id"])).mappings().first()
        if row is None:
            raise HTTPException(status_code=404, detail="Task not found")
        connection.execute(update(notification_table).where(
            notification_table.c.sales_person_id == user["user_id"],
            notification_table.c.task_id == task_id,
            notification_table.c.is_read.is_(False),
        ).values(is_read=True, read_at=now))
        return {"task": _task_response(connection, row)}


@router.patch("/tasks/{task_id}")
def update_task_status(
    task_id: int,
    changes: TaskStatusInput,
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, Any]:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    completed_at = now if changes.status == 1 else None
    with engine.begin() as connection:
        result = connection.execute(update(tasks_table).where(
            tasks_table.c.task_id == task_id,
            tasks_table.c.assigned_to.contains([user["user_id"]]),
        ).values(status=changes.status, completed_at=completed_at))
        if result.rowcount != 1:
            raise HTTPException(status_code=404, detail="Task not found")
        row = connection.execute(_task_statement(
            task_id, user["user_id"])).mappings().one()
        return {"task": _task_response(connection, row)}


@router.get("/notifications")
def list_notifications(
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, list[dict[str, Any]]]:
    valid_notification = and_(
        or_(
            notification_table.c.type == 1,
            notification_table.c.type == 2,
            notification_table.c.type == 3,
        ),
        or_(
            and_(
                notification_table.c.type == 1,
                notification_table.c.lead_id.is_not(None),
            ),
            and_(
                notification_table.c.type == 2,
                notification_table.c.lead_id.is_not(None),
            ),
            and_(
                notification_table.c.type == 3,
                notification_table.c.task_id.is_not(None),
            ),
        ),
    )
    statement = select(notification_table).where(
        notification_table.c.sales_person_id == user["user_id"],
        notification_table.c.is_read.is_(False),
        valid_notification,
    ).order_by(notification_table.c.created_datetime.asc())
    with engine.connect() as connection:
        rows = connection.execute(statement).mappings().all()
    return {"notifications": [_notification_response(row) for row in rows]}


@router.patch("/notifications/{notification_id}/read")
def mark_notification_read(
    notification_id: int,
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, bool]:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with engine.begin() as connection:
        result = connection.execute(update(notification_table).where(
            notification_table.c.n_id == notification_id,
            notification_table.c.sales_person_id == user["user_id"],
        ).values(is_read=True, read_at=now))
    if result.rowcount != 1:
        raise HTTPException(status_code=404, detail="Notification not found")
    return {"read": True}
