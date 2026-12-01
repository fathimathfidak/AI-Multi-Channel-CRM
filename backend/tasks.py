"""Admin task management routes and task assignment notifications."""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, insert, select, update

from backend.auth import admin_user
from backend.date_time import (
    attach_timestamp_metadata,
    opt_in_utc_timestamp_metadata,
    utc_now_naive,
)
from backend.database import (
    engine,
    notification_table,
    notification_types_table,
    priority_table,
    task_types_table,
    tasks_table,
    users_table,
)


router = APIRouter(prefix="/admin/tasks", tags=["tasks"])
SALES_PERSON_USER_TYPE_ID = 3
ACTIVE_STATUS = 1
PENDING_STATUS = 0
COMPLETED_STATUS = 1
TASK_ASSIGNED_NOTIFICATION = "task_assigned"


class TaskInput(BaseModel):
    assigned_to: list[int] = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str | None = None
    task_type: int
    priority: int
    status: int = Field(default=PENDING_STATUS, ge=0, le=1)


class TaskResponse(BaseModel):
    task_id: int
    assigned_to: list[int]
    assigned_to_name: str
    title: str
    description: str | None
    task_type: int
    task_type_name: str
    priority: int
    priority_name: str
    status: int
    created_at: datetime
    completed_at: datetime | None
    assigned_by: int
    assigned_by_name: str
    timestamp_metadata: dict[str, str] = Field(default_factory=dict)


def _task_response(row: Any) -> dict[str, Any]:
    return TaskResponse(
        task_id=row["task_id"],
        assigned_to=row["assigned_to"],
        assigned_to_name=row["assigned_to_name"],
        title=row["title"],
        description=row["description"],
        task_type=row["task_type"],
        task_type_name=row["task_type_name"],
        priority=row["priority"],
        priority_name=row["priority_name"],
        status=row["status"],
        created_at=row["created_at"],
        completed_at=row["completed_at"],
        assigned_by=row["assigned_by"],
        assigned_by_name=(
            f'{row["assigned_by_first_name"]} '
            f'{row["assigned_by_last_name"] or ""}'
        ).strip(),
        timestamp_metadata=row.get("timestamp_metadata", {}),
    ).model_dump(mode="json")


def _task_statement(task_id: int | None = None):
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
            .join(
                task_types_table,
                tasks_table.c.task_type == task_types_table.c.task_type_id,
            )
            .join(
                priority_table,
                tasks_table.c.priority == priority_table.c.priority_id,
            )
            .join(
                assigned_by_user,
                tasks_table.c.assigned_by
                == assigned_by_user.c.user_id,
            )
        )
    )
    if task_id is not None:
        statement = statement.where(tasks_table.c.task_id == task_id)
    return statement.order_by(tasks_table.c.created_at.desc())


def _assigned_to_name(connection: Any, assigned_to: list[int]) -> str:
    rows = connection.execute(select(
        users_table.c.user_id,
        users_table.c.first_name,
        users_table.c.last_name,
    ).where(users_table.c.user_id.in_(assigned_to))).mappings().all()
    names = {row["user_id"]: f'{row["first_name"]} {row["last_name"] or ""}'.strip()
             for row in rows}
    return ", ".join(names[user_id] for user_id in assigned_to if user_id in names)


def _validate_references(connection: Any, task: TaskInput) -> None:
    if len(set(task.assigned_to)) != len(task.assigned_to):
        raise HTTPException(
            status_code=422,
            detail="Assign To must not contain duplicate Sales Persons",
        )
    sales_persons = connection.execute(select(users_table.c.user_id).where(
        users_table.c.user_id.in_(task.assigned_to),
        users_table.c.user_type_id == SALES_PERSON_USER_TYPE_ID,
        users_table.c.status == ACTIVE_STATUS,
    )).scalars().all()
    if set(sales_persons) != set(task.assigned_to):
        raise HTTPException(
            status_code=422,
            detail="Assign To must be an active Sales Person",
        )
    if connection.execute(select(task_types_table.c.task_type_id).where(
        task_types_table.c.task_type_id == task.task_type,
    )).first() is None:
        raise HTTPException(status_code=422, detail="Invalid task type")
    if connection.execute(select(priority_table.c.priority_id).where(
        priority_table.c.priority_id == task.priority,
    )).first() is None:
        raise HTTPException(status_code=422, detail="Invalid priority")


@router.get("/options")
def task_options(
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, list[dict[str, Any]]]:
    with engine.connect() as connection:
        sales_persons = connection.execute(select(
            users_table.c.user_id,
            users_table.c.first_name,
            users_table.c.last_name,
        ).where(
            users_table.c.user_type_id == SALES_PERSON_USER_TYPE_ID,
            users_table.c.status == ACTIVE_STATUS,
        ).order_by(
            users_table.c.first_name, users_table.c.last_name
        )).mappings().all()
        task_types = connection.execute(select(task_types_table).order_by(
            task_types_table.c.task_type_id,
        )).mappings().all()
        priorities = connection.execute(select(priority_table).order_by(
            priority_table.c.priority_id,
        )).mappings().all()
    return {
        "sales_persons": [dict(row) for row in sales_persons],
        "task_types": [dict(row) for row in task_types],
        "priorities": [dict(row) for row in priorities],
    }


@router.get("")
def list_tasks(
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, list[dict[str, Any]]]:
    with engine.connect() as connection:
        rows = connection.execute(_task_statement()).mappings().all()
        rows = attach_timestamp_metadata(
            connection,
            "public.tasks",
            rows,
            "task_id",
        )
        rows = [dict(row, assigned_to_name=_assigned_to_name(
            connection, row["assigned_to"])) for row in rows]
    return {"tasks": [_task_response(row) for row in rows]}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_task(
    task: TaskInput,
    user: dict[str, Any] = Depends(admin_user),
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
        _validate_references(connection, task)
        result = connection.execute(insert(tasks_table).values(**values))
        task_id = int(result.inserted_primary_key[0])
        notification_type = connection.execute(
            select(notification_types_table.c.id).where(
                notification_types_table.c.name == TASK_ASSIGNED_NOTIFICATION
            )
        ).scalar_one()
        for sales_person_id in task.assigned_to:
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
        row = connection.execute(_task_statement(task_id)).mappings().one()
        row = dict(row)
        row = attach_timestamp_metadata(
            connection,
            "public.tasks",
            [row],
            "task_id",
        )[0]
        row["assigned_to_name"] = _assigned_to_name(
            connection, row["assigned_to"])
    return {"task": _task_response(row)}


@router.get("/{task_id}")
def get_task(
    task_id: int,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    with engine.connect() as connection:
        row = connection.execute(_task_statement(task_id)).mappings().first()
        if row is not None:
            row = dict(row)
            row = attach_timestamp_metadata(
                connection,
                "public.tasks",
                [row],
                "task_id",
            )[0]
            row["assigned_to_name"] = _assigned_to_name(
                connection, row["assigned_to"])
    if row is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return {"task": _task_response(row)}


@router.patch("/{task_id}")
def update_task(
    task_id: int,
    changes: TaskInput,
    _user: dict[str, Any] = Depends(admin_user),
) -> dict[str, Any]:
    now = utc_now_naive()
    values = changes.model_dump(exclude={"status"})
    values["title"] = changes.title.strip()
    if not values["title"]:
        raise HTTPException(status_code=422, detail="Task title is required")
    values["completed_at"] = (
        now if changes.status == COMPLETED_STATUS else None
    )
    values["status"] = changes.status
    with engine.begin() as connection:
        opt_in_utc_timestamp_metadata(connection)
        _validate_references(connection, changes)
        result = connection.execute(update(tasks_table).where(
            tasks_table.c.task_id == task_id,
        ).values(**values))
        if result.rowcount != 1:
            raise HTTPException(status_code=404, detail="Task not found")
        row = connection.execute(_task_statement(task_id)).mappings().one()
        row = dict(row)
        row = attach_timestamp_metadata(
            connection,
            "public.tasks",
            [row],
            "task_id",
        )[0]
        row["assigned_to_name"] = _assigned_to_name(
            connection, row["assigned_to"])
    return {"task": _task_response(row)}


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_task(
    task_id: int,
    _user: dict[str, Any] = Depends(admin_user),
) -> None:
    with engine.begin() as connection:
        task = connection.execute(select(tasks_table.c.task_id).where(
            tasks_table.c.task_id == task_id,
        ).with_for_update()).first()
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found")
        connection.execute(delete(notification_table).where(
            notification_table.c.task_id == task_id,
        ))
        result = connection.execute(delete(tasks_table).where(
            tasks_table.c.task_id == task_id,
        ))
        if result.rowcount != 1:
            raise HTTPException(status_code=404, detail="Task not found")
