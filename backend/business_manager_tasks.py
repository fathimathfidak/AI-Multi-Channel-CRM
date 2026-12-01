"""Business Manager task routes scoped to the authenticated manager."""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, insert, select, update

from backend.auth import business_manager_user
from backend.date_time import (
    attach_timestamp_metadata,
    opt_in_utc_timestamp_metadata,
    utc_now_naive,
)
from backend.database import (
    business_manager_assignments_table,
    engine,
    notification_table,
    notification_types_table,
    priority_table,
    task_types_table,
    tasks_table,
    users_table,
)
from backend.tasks import (
    ACTIVE_STATUS,
    COMPLETED_STATUS,
    PENDING_STATUS,
    TASK_ASSIGNED_NOTIFICATION,
    _assigned_to_name,
)


router = APIRouter(prefix="/business-manager/tasks",
                   tags=["business-manager-tasks"])


class BusinessManagerTaskInput(BaseModel):
    assigned_to: list[int] = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str | None = None
    task_type: int
    priority: int
    status: int = Field(default=PENDING_STATUS, ge=0, le=1)


def _task_statement(task_id: int | None = None, manager_id: int | None = None):
    assigned_by_user = users_table.alias("assigned_by_user")
    statement = (
        select(
            tasks_table,
            task_types_table.c.name.label("task_type_name"),
            priority_table.c.name.label("priority_name"),
            assigned_by_user.c.first_name.label("assigned_by_first_name"),
            assigned_by_user.c.last_name.label("assigned_by_last_name"),
        )
        .select_from(
            tasks_table
            .join(task_types_table,
                  tasks_table.c.task_type == task_types_table.c.task_type_id)
            .join(priority_table,
                  tasks_table.c.priority == priority_table.c.priority_id)
            .join(assigned_by_user,
                  tasks_table.c.assigned_by == assigned_by_user.c.user_id)
        )
    )
    if task_id is not None:
        statement = statement.where(tasks_table.c.task_id == task_id)
    if manager_id is not None:
        statement = statement.where(tasks_table.c.assigned_by == manager_id)
    return statement.order_by(tasks_table.c.created_at.desc())


def _task_response(connection: Any, row: Any) -> dict[str, Any]:
    assigned_to = list(row["assigned_to"])
    return {
        "task_id": row["task_id"],
        "assigned_to": assigned_to,
        "assigned_to_name": _assigned_to_name(connection, assigned_to),
        "title": row["title"],
        "description": row["description"],
        "task_type": row["task_type"],
        "task_type_name": row["task_type_name"],
        "priority": row["priority"],
        "priority_name": row["priority_name"],
        "status": row["status"],
        "created_at": row["created_at"],
        "completed_at": row["completed_at"],
        "timestamp_metadata": row.get("timestamp_metadata", {}),
    }


def _validate_task_references(
    connection: Any,
    task: BusinessManagerTaskInput,
    manager_id: int,
) -> None:
    if len(set(task.assigned_to)) != len(task.assigned_to):
        raise HTTPException(
            status_code=422,
            detail="Assign To must not contain duplicate Sales Persons",
        )
    assigned_people = connection.execute(select(
        business_manager_assignments_table.c.sales_person_id,
    ).select_from(
        business_manager_assignments_table.join(
            users_table,
            business_manager_assignments_table.c.sales_person_id
            == users_table.c.user_id,
        )
    ).where(
        business_manager_assignments_table.c.business_manager_id == manager_id,
        business_manager_assignments_table.c.unassigned_at.is_(None),
        users_table.c.user_type_id == 3,
        users_table.c.status == ACTIVE_STATUS,
        business_manager_assignments_table.c.sales_person_id.in_(
            task.assigned_to),
    )).scalars().all()
    if set(assigned_people) != set(task.assigned_to):
        raise HTTPException(
            status_code=403,
            detail="You can only assign tasks to your active Sales Persons",
        )
    if connection.execute(select(task_types_table.c.task_type_id).where(
        task_types_table.c.task_type_id == task.task_type,
    )).first() is None:
        raise HTTPException(status_code=422, detail="Invalid task type")
    if connection.execute(select(priority_table.c.priority_id).where(
        priority_table.c.priority_id == task.priority,
    )).first() is None:
        raise HTTPException(status_code=422, detail="Invalid priority")


def _notification_type(connection: Any) -> int:
    return connection.execute(select(notification_types_table.c.id).where(
        notification_types_table.c.name == TASK_ASSIGNED_NOTIFICATION,
    )).scalar_one()


def _notify(connection: Any, sales_person_ids: list[int], task_id: int,
            now: datetime) -> None:
    notification_type = _notification_type(connection)
    for sales_person_id in sales_person_ids:
        connection.execute(insert(notification_table).values(
            sales_person_id=sales_person_id,
            lead_id=None,
            task_id=task_id,
            title="New Task Assigned",
            message="You have a new task assigned to you.",
            type=notification_type,
            created_datetime=now,
            is_read=False,
            read_at=None,
        ))


@router.get("/options")
def task_options(
    user: dict[str, Any] = Depends(business_manager_user),
) -> dict[str, list[dict[str, Any]]]:
    with engine.connect() as connection:
        sales_persons = connection.execute(select(
            users_table.c.user_id,
            users_table.c.first_name,
            users_table.c.last_name,
        ).select_from(
            business_manager_assignments_table.join(
                users_table,
                business_manager_assignments_table.c.sales_person_id
                == users_table.c.user_id,
            )
        ).where(
            business_manager_assignments_table.c.business_manager_id
            == user["user_id"],
            business_manager_assignments_table.c.unassigned_at.is_(None),
            users_table.c.user_type_id == 3,
            users_table.c.status == ACTIVE_STATUS,
        ).order_by(users_table.c.first_name, users_table.c.last_name)).mappings().all()
        task_types = connection.execute(select(task_types_table).order_by(
            task_types_table.c.task_type_id)).mappings().all()
        priorities = connection.execute(select(priority_table).order_by(
            priority_table.c.priority_id)).mappings().all()
    return {
        "sales_persons": [dict(row) for row in sales_persons],
        "task_types": [dict(row) for row in task_types],
        "priorities": [dict(row) for row in priorities],
    }


@router.get("")
def list_tasks(
    user: dict[str, Any] = Depends(business_manager_user),
) -> dict[str, list[dict[str, Any]]]:
    with engine.connect() as connection:
        rows = connection.execute(_task_statement(
            manager_id=user["user_id"])).mappings().all()
        rows = attach_timestamp_metadata(
            connection,
            "public.tasks",
            rows,
            "task_id",
        )
        return {"tasks": [_task_response(connection, row) for row in rows]}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_task(
    task: BusinessManagerTaskInput,
    user: dict[str, Any] = Depends(business_manager_user),
) -> dict[str, Any]:
    title = task.title.strip()
    if not title:
        raise HTTPException(status_code=422, detail="Task title is required")
    now = utc_now_naive()
    values = {
        "assigned_to": task.assigned_to,
        "title": title,
        "description": task.description,
        "task_type": task.task_type,
        "priority": task.priority,
        "status": PENDING_STATUS,
        "created_at": now,
        "completed_at": None,
        "assigned_by": user["user_id"],
    }
    with engine.begin() as connection:
        opt_in_utc_timestamp_metadata(connection)
        _validate_task_references(connection, task, user["user_id"])
        result = connection.execute(insert(tasks_table).values(**values))
        task_id = int(result.inserted_primary_key[0])
        _notify(connection, task.assigned_to, task_id, now)
        row = connection.execute(_task_statement(task_id,
                                                 user["user_id"])).mappings().one()
        row = attach_timestamp_metadata(
            connection,
            "public.tasks",
            [row],
            "task_id",
        )[0]
        return {"task": _task_response(connection, row)}


@router.get("/{task_id}")
def get_task(
    task_id: int,
    user: dict[str, Any] = Depends(business_manager_user),
) -> dict[str, Any]:
    with engine.connect() as connection:
        row = connection.execute(_task_statement(task_id,
                                                 user["user_id"])).mappings().first()
        if row is None:
            raise HTTPException(status_code=404, detail="Task not found")
        row = attach_timestamp_metadata(
            connection,
            "public.tasks",
            [row],
            "task_id",
        )[0]
        return {"task": _task_response(connection, row)}


@router.patch("/{task_id}")
def update_task(
    task_id: int,
    changes: BusinessManagerTaskInput,
    user: dict[str, Any] = Depends(business_manager_user),
) -> dict[str, Any]:
    now = utc_now_naive()
    title = changes.title.strip()
    if not title:
        raise HTTPException(status_code=422, detail="Task title is required")
    values = changes.model_dump(exclude={"status"})
    values["title"] = title
    values["completed_at"] = now if changes.status == COMPLETED_STATUS else None
    values["status"] = changes.status
    with engine.begin() as connection:
        opt_in_utc_timestamp_metadata(connection)
        _validate_task_references(connection, changes, user["user_id"])
        current = connection.execute(select(tasks_table.c.assigned_to).where(
            tasks_table.c.task_id == task_id,
            tasks_table.c.assigned_by == user["user_id"],
        )).scalar_one_or_none()
        if current is None:
            raise HTTPException(status_code=404, detail="Task not found")
        result = connection.execute(update(tasks_table).where(
            tasks_table.c.task_id == task_id,
            tasks_table.c.assigned_by == user["user_id"],
        ).values(**values))
        if result.rowcount != 1:
            raise HTTPException(status_code=404, detail="Task not found")
        added_people = [user_id for user_id in changes.assigned_to
                        if user_id not in current]
        if added_people:
            _notify(connection, added_people, task_id, now)
        row = connection.execute(_task_statement(task_id,
                                                 user["user_id"])).mappings().one()
        row = attach_timestamp_metadata(
            connection,
            "public.tasks",
            [row],
            "task_id",
        )[0]
        return {"task": _task_response(connection, row)}


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_task(
    task_id: int,
    user: dict[str, Any] = Depends(business_manager_user),
) -> None:
    with engine.begin() as connection:
        task = connection.execute(select(tasks_table.c.task_id).where(
            tasks_table.c.task_id == task_id,
            tasks_table.c.assigned_by == user["user_id"],
        ).with_for_update()).first()
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found")
        connection.execute(delete(notification_table).where(
            notification_table.c.task_id == task_id,
        ))
        result = connection.execute(delete(tasks_table).where(
            tasks_table.c.task_id == task_id,
            tasks_table.c.assigned_by == user["user_id"],
        ))
        if result.rowcount != 1:
            raise HTTPException(status_code=404, detail="Task not found")
