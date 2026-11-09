"""Sales Person task, completion, and task-notification endpoints."""

from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select, text, update

from backend.auth import sales_person_user
from backend.database import (
    engine,
    notification_table,
    notification_types_table,
    priority_table,
    task_types_table,
    tasks_table,
    users_table,
)
from backend.tasks import _assigned_to_name


router = APIRouter(prefix="/sales-person", tags=["sales-person-tasks"])

class TaskStatusInput(BaseModel):
    status: int = Field(ge=0, le=1)


def _dashboard_period_bounds(
    period: str,
    today: date,
) -> tuple[datetime, datetime]:
    if period == "this_month":
        start = today.replace(day=1)
        end = (
            start.replace(year=start.year + 1, month=1)
            if start.month == 12
            else start.replace(month=start.month + 1)
        )
    elif period == "last_month":
        end = today.replace(day=1)
        start = (
            end.replace(year=end.year - 1, month=12)
            if end.month == 1
            else end.replace(month=end.month - 1)
        )
    elif period == "this_week":
        start = today - timedelta(days=today.weekday())
        end = start + timedelta(days=7)
    else:
        start = today.replace(month=1, day=1)
        end = start.replace(year=start.year + 1)
    return datetime.combine(start, time.min), datetime.combine(end, time.min)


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


@router.get("/dashboard")
def sales_person_dashboard(
    user: dict[str, Any] = Depends(sales_person_user),
    period: str = Query(
        default="this_month",
        pattern="^(this_month|last_month|this_week|this_year)$",
    ),
) -> dict[str, Any]:
    """Return dashboard data scoped to the authenticated salesperson."""
    now = datetime.now().replace(microsecond=0)
    today = now.date()
    start_date, end_date = _dashboard_period_bounds(period, today)
    tomorrow_start = datetime.combine(today + timedelta(days=1), time.min)
    recent_since = now - timedelta(days=30)
    sales_person_id = int(user["user_id"])

    summary_query = text(
        """
        /* salesperson_dashboard_summary */
        WITH my_leads AS (
            SELECT assignment.lead_id,
                   MAX(assignment.assigned_at) AS assigned_at
            FROM public.lead_assignments AS assignment
            WHERE assignment.user_id = :sales_person_id
              AND assignment.unassigned_at IS NULL
            GROUP BY assignment.lead_id
        ),
        categorized AS (
            SELECT my_leads.lead_id,
                   my_leads.assigned_at,
                   EXISTS (
                       SELECT 1
                       FROM public.sales AS sale
                       WHERE sale.lead_id = my_leads.lead_id
                   ) AS is_converted
            FROM my_leads
        )
        SELECT COUNT(*) AS total_leads,
               COUNT(*) FILTER (
                   WHERE assigned_at >= :start_date
                     AND assigned_at < :end_date
               ) AS new_leads,
               COUNT(*) FILTER (WHERE is_converted) AS converted_leads,
               COUNT(*) FILTER (WHERE NOT is_converted) AS pending_leads
        FROM categorized
        """
    )
    followup_stats_query = text(
        """
        /* salesperson_dashboard_followup_stats */
        SELECT COUNT(*) FILTER (
                   WHERE lower(status.name) NOT IN ('completed', 'cancelled')
                     AND lower(status.name) <> 'overdue'
                     AND COALESCE(followup.f_next_datetime,
                                  followup.f_datetime) >= :now
               ) AS pending,
               COUNT(*) FILTER (
                   WHERE lower(status.name) NOT IN ('completed', 'cancelled')
                     AND (
                         lower(status.name) = 'overdue'
                         OR COALESCE(followup.f_next_datetime,
                                     followup.f_datetime) < :now
                     )
               ) AS overdue,
               COUNT(*) FILTER (
                   WHERE lower(status.name) = 'completed'
                     AND followup.f_datetime >= :start_date
                     AND followup.f_datetime < :end_date
               ) AS completed,
               COUNT(*) FILTER (
                   WHERE lower(status.name) NOT IN ('completed', 'cancelled')
                     AND COALESCE(followup.f_next_datetime,
                                  followup.f_datetime) >= :today_start
                     AND COALESCE(followup.f_next_datetime,
                                  followup.f_datetime) < :tomorrow_start
               ) AS today
        FROM public.follow_ups AS followup
        JOIN public.follow_up_status AS status
          ON status.follow_up_status_id = followup.f_status
        WHERE EXISTS (
            SELECT 1
            FROM public.lead_assignments AS assignment
            WHERE assignment.lead_id = followup.f_lead_id
              AND assignment.user_id = :sales_person_id
              AND assignment.unassigned_at IS NULL
        )
        """
    )
    today_followups_query = text(
        """
        /* salesperson_dashboard_today_followups */
        SELECT followup.follow_id,
               followup.f_lead_id AS lead_id,
               COALESCE(NULLIF(BTRIM(lead.name), ''),
                        NULLIF(BTRIM(lead.company), ''),
                        'Unnamed lead') AS lead_name,
               followup_type.name AS followup_type,
               COALESCE(followup.f_next_datetime,
                        followup.f_datetime) AS scheduled_at,
               status.name AS status,
               (
                   lower(status.name) = 'overdue'
                   OR COALESCE(followup.f_next_datetime,
                               followup.f_datetime) < :now
               ) AS is_overdue,
               (
                   COALESCE(followup.f_next_datetime,
                            followup.f_datetime) >= :today_start
                   AND COALESCE(followup.f_next_datetime,
                                followup.f_datetime) < :tomorrow_start
               ) AS is_today
        FROM public.follow_ups AS followup
        JOIN public.follow_up_status AS status
          ON status.follow_up_status_id = followup.f_status
        LEFT JOIN public.follow_up_types AS followup_type
          ON followup_type.follow_up_type_id = followup.f_type
        JOIN public.leads AS lead
          ON lead.lead_id = followup.f_lead_id
        WHERE lower(status.name) NOT IN ('completed', 'cancelled')
          AND EXISTS (
              SELECT 1
              FROM public.lead_assignments AS assignment
              WHERE assignment.lead_id = followup.f_lead_id
                AND assignment.user_id = :sales_person_id
                AND assignment.unassigned_at IS NULL
          )
          AND (
              COALESCE(followup.f_next_datetime,
                       followup.f_datetime) < :now
              OR (
                  COALESCE(followup.f_next_datetime,
                           followup.f_datetime) >= :today_start
                  AND COALESCE(followup.f_next_datetime,
                               followup.f_datetime) < :tomorrow_start
              )
          )
        ORDER BY is_overdue DESC, scheduled_at ASC, followup.follow_id ASC
        LIMIT 8
        """
    )
    pending_tasks_query = text(
        """
        /* salesperson_dashboard_pending_tasks */
        SELECT task.task_id,
               task.title,
               task.description,
               task.status,
               task.created_at,
               task_type.name AS task_type_name,
               priority.name AS priority_name
        FROM public.tasks AS task
        JOIN public.task_types AS task_type
          ON task_type.task_type_id = task.task_type
        JOIN public.priority AS priority
          ON priority.priority_id = task.priority
        WHERE task.status = 0
          AND task.assigned_to @> jsonb_build_array(:sales_person_id)
        ORDER BY task.created_at DESC, task.task_id DESC
        LIMIT 4
        """
    )
    activities_query = text(
        """
        /* salesperson_dashboard_recent_activities */
        SELECT activity.id,
               activity.activity_type,
               activity.description,
               activity.created_at,
               activity.lead_id,
               activity.task_id
        FROM (
            SELECT concat('lead-', notification.n_id) AS id,
                   'lead_assigned' AS activity_type,
                   concat(
                       'New lead assigned: ',
                       COALESCE(NULLIF(BTRIM(lead.name), ''),
                                NULLIF(BTRIM(lead.company), ''),
                                concat('Lead #', lead.lead_id))
                   ) AS description,
                   notification.created_datetime AS created_at,
                   notification.lead_id,
                   NULL::integer AS task_id
            FROM public.notification_table AS notification
            JOIN public.leads AS lead
              ON lead.lead_id = notification.lead_id
            WHERE notification.sales_person_id = :sales_person_id
              AND notification.type = 1
              AND notification.created_datetime >= :recent_since

            UNION ALL

            SELECT concat('task-assigned-', notification.n_id) AS id,
                   'task_assigned' AS activity_type,
                   concat('New task assigned: ', task.title) AS description,
                   notification.created_datetime AS created_at,
                   NULL::integer AS lead_id,
                   task.task_id
            FROM public.notification_table AS notification
            JOIN public.tasks AS task
              ON task.task_id = notification.task_id
            WHERE notification.sales_person_id = :sales_person_id
              AND notification.type = 3
              AND notification.created_datetime >= :recent_since
              AND task.assigned_to @> jsonb_build_array(:sales_person_id)

            UNION ALL

            SELECT concat('task-completed-', task.task_id) AS id,
                   'task_completed' AS activity_type,
                   concat('Task completed: ', task.title) AS description,
                   task.completed_at AS created_at,
                   NULL::integer AS lead_id,
                   task.task_id
            FROM public.tasks AS task
            WHERE task.status = 1
              AND task.completed_at IS NOT NULL
              AND task.completed_at >= :recent_since
              AND task.assigned_to @> jsonb_build_array(:sales_person_id)
        ) AS activity
        ORDER BY activity.created_at DESC
        LIMIT 6
        """
    )
    query_parameters = {
        "sales_person_id": sales_person_id,
        "start_date": start_date,
        "end_date": end_date,
        "now": now,
        "today_start": datetime.combine(today, time.min),
        "tomorrow_start": tomorrow_start,
        "recent_since": recent_since,
    }

    with engine.connect() as connection:
        summary = connection.execute(
            summary_query, query_parameters
        ).mappings().one()
        followup_stats = connection.execute(
            followup_stats_query, query_parameters
        ).mappings().one()
        today_followups = connection.execute(
            today_followups_query, query_parameters
        ).mappings().all()
        pending_tasks = connection.execute(
            pending_tasks_query, query_parameters
        ).mappings().all()
        recent_activities = connection.execute(
            activities_query, query_parameters
        ).mappings().all()

    total_leads = int(summary["total_leads"] or 0)
    converted_leads = int(summary["converted_leads"] or 0)
    pending_leads = int(summary["pending_leads"] or 0)
    pipeline = [
        {
            "label": "Not converted",
            "count": pending_leads,
            "percentage": (
                round(pending_leads * 100 / total_leads, 1)
                if total_leads
                else 0
            ),
        },
        {
            "label": "Converted",
            "count": converted_leads,
            "percentage": (
                round(converted_leads * 100 / total_leads, 1)
                if total_leads
                else 0
            ),
        },
    ]
    return {
        "salesperson": {
            "first_name": user["first_name"],
            "last_name": user.get("last_name"),
        },
        "period": period,
        "summary": {
            "total_leads": total_leads,
            "new_leads": int(summary["new_leads"] or 0),
            "pending_leads": pending_leads,
            "converted_leads": converted_leads,
        },
        "followups": {
            "pending": int(followup_stats["pending"] or 0),
            "overdue": int(followup_stats["overdue"] or 0),
            "completed": int(followup_stats["completed"] or 0),
            "today_count": int(followup_stats["today"] or 0),
            "completed_period_basis": "scheduled_date",
            "today": [dict(row) for row in today_followups],
        },
        "pipeline": pipeline,
        "pending_tasks": [dict(row) for row in pending_tasks],
        "recent_activities": [dict(row) for row in recent_activities],
    }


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
        "read_at": row.get("read_at"),
    }
    if "follow_up_id" in row:
        response["follow_up_id"] = row["follow_up_id"]
    return response


@router.get("/tasks")
def list_tasks(
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, list[dict[str, Any]]]:
    with engine.connect() as connection:
        rows = connection.execute(_task_statement(
            sales_person_id=user["user_id"])).mappings().all()
        return {"tasks": [_task_response(connection, row) for row in rows]}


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
    unread_only: bool = Query(default=True),
    limit: int = Query(default=100, ge=1, le=100),
) -> dict[str, Any]:
    assignment_reminder_type = (
        select(notification_types_table.c.id)
        .where(notification_types_table.c.name == "assignment_reminder")
        .scalar_subquery()
    )
    valid_notification = and_(
        or_(
            notification_table.c.type == 1,
            notification_table.c.type == 2,
            notification_table.c.type == 3,
            notification_table.c.type == assignment_reminder_type,
        ),
        or_(
            and_(
                or_(
                    notification_table.c.type == 1,
                    notification_table.c.type == 2,
                    notification_table.c.type == assignment_reminder_type,
                ),
                notification_table.c.lead_id.is_not(None),
            ),
            and_(
                notification_table.c.type == 3,
                notification_table.c.task_id.is_not(None),
            ),
        ),
    )
    filters = [
        notification_table.c.sales_person_id == user["user_id"],
        valid_notification,
    ]
    if unread_only:
        filters.append(notification_table.c.is_read.is_(False))

    statement = (
        select(notification_table)
        .where(*filters)
        .order_by(notification_table.c.created_datetime.desc())
        .limit(limit)
    )
    unread_count_statement = select(func.count()).select_from(
        notification_table
    ).where(
        notification_table.c.sales_person_id == user["user_id"],
        notification_table.c.is_read.is_(False),
        valid_notification,
    )
    with engine.connect() as connection:
        rows = connection.execute(statement).mappings().all()
        unread_count = connection.execute(
            unread_count_statement).scalar_one()
    return {
        "notifications": [_notification_response(row) for row in rows],
        "unread_count": unread_count,
    }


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


@router.patch("/notifications/{notification_id}/unread")
def mark_notification_unread(
    notification_id: int,
    user: dict[str, Any] = Depends(sales_person_user),
) -> dict[str, bool]:
    with engine.begin() as connection:
        result = connection.execute(update(notification_table).where(
            notification_table.c.n_id == notification_id,
            notification_table.c.sales_person_id == user["user_id"],
        ).values(is_read=False, read_at=None))
    if result.rowcount != 1:
        raise HTTPException(status_code=404, detail="Notification not found")
    return {"read": False}
