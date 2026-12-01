"""Scheduled job for Sales Person CRM Follow-Up reminders."""

import logging
from datetime import datetime
from typing import Any

from sqlalchemy import and_, func, insert, literal_column, or_, select, text

from backend.database import (
    engine,
    follow_up_status_table,
    follow_ups_table,
    lead_assignments_table,
    leads_table,
    notification_table,
    users_table,
)
from backend.date_time import (
    followup_schedule_marker_sql,
    opt_in_utc_timestamp_metadata,
)


REMINDER_TYPE = 2
REMINDER_TITLE = "Follow-Up Reminder"
REMINDER_MESSAGE = (
    "Reminder: You have a follow-up scheduled for this lead."
)
REMINDER_JOB_LOCK = 20260918
REMINDER_INTERVAL = literal_column("INTERVAL '10 minutes'")
UTC_NOW = literal_column("timezone('UTC', CURRENT_TIMESTAMP)")

logger = logging.getLogger(__name__)


def effective_scheduled_time():
    return func.coalesce(
        follow_ups_table.c.f_next_datetime,
        follow_ups_table.c.f_datetime,
    )


def effective_reminder_time():
    return (effective_scheduled_time() - REMINDER_INTERVAL).label(
        "effective_reminder_time"
    )


def get_terminal_status_ids(connection: Any) -> set[int]:
    rows = connection.execute(
        select(follow_up_status_table.c.follow_up_status_id).where(
            follow_up_status_table.c.name.ilike("completed")
            | follow_up_status_table.c.name.ilike("cancelled")
        )
    ).scalars().all()
    return set(rows)


def get_due_followups(
    connection: Any,
    terminal_status_ids: set[int],
) -> list[dict[str, Any]]:
    scheduled_time = effective_scheduled_time()
    standardized_marker = text(followup_schedule_marker_sql("follow_ups"))
    legacy_marker = text(f"NOT ({followup_schedule_marker_sql('follow_ups')})")
    statement = select(
        follow_ups_table.c.follow_id,
        follow_ups_table.c.f_lead_id.label("lead_id"),
        leads_table.c.name.label("lead_name"),
        follow_ups_table.c.f_status,
        effective_reminder_time(),
    ).select_from(
        follow_ups_table.join(
            leads_table,
            follow_ups_table.c.f_lead_id == leads_table.c.lead_id,
        )
    ).where(
        or_(
            and_(
                standardized_marker,
                scheduled_time > UTC_NOW,
                scheduled_time <= UTC_NOW + REMINDER_INTERVAL,
            ),
            and_(
                legacy_marker,
                scheduled_time > func.current_timestamp(),
                scheduled_time <= func.current_timestamp() + REMINDER_INTERVAL,
            ),
        ),
        text(
            """follow_ups.f_notes LIKE '%"_manual_crm_followup": true%'"""
        ),
    ).order_by(follow_ups_table.c.follow_id)
    if terminal_status_ids:
        statement = statement.where(
            ~follow_ups_table.c.f_status.in_(terminal_status_ids))
    rows = connection.execute(statement).mappings().all()
    return [dict(row) for row in rows]


def get_active_sales_person(
    connection: Any, lead_id: int
) -> dict[str, Any] | None:
    statement = select(
        users_table.c.user_id.label("sales_person_id"),
        users_table.c.first_name,
        users_table.c.last_name,
    ).select_from(
        lead_assignments_table.join(
            users_table,
            lead_assignments_table.c.user_id == users_table.c.user_id,
        )
    ).where(
        lead_assignments_table.c.lead_id == lead_id,
        lead_assignments_table.c.unassigned_at.is_(None),
        users_table.c.user_type_id == 3,
        users_table.c.status == 1,
    ).order_by(lead_assignments_table.c.assigned_at.desc()).limit(1)
    row = connection.execute(statement).mappings().first()
    return dict(row) if row else None


def reminder_already_sent(connection: Any, follow_up_id: int) -> bool:
    statement = select(notification_table.c.n_id).where(
        notification_table.c.follow_up_id == follow_up_id,
        notification_table.c.type == REMINDER_TYPE,
        notification_table.c.title == REMINDER_TITLE,
    ).limit(1)
    return connection.execute(statement).first() is not None


def create_followup_reminder(
    connection: Any,
    follow_up: dict[str, Any],
    sales_person: dict[str, Any],
) -> int:
    opt_in_utc_timestamp_metadata(connection)
    result = connection.execute(insert(notification_table).values(
        sales_person_id=sales_person["sales_person_id"],
        lead_id=follow_up["lead_id"],
        task_id=None,
        follow_up_id=follow_up["follow_id"],
        type=REMINDER_TYPE,
        title=REMINDER_TITLE,
        message=REMINDER_MESSAGE,
        is_read=False,
        read_at=None,
        created_datetime=UTC_NOW,
    ))
    return int(result.inserted_primary_key[0])


def _format_datetime(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    return str(value)


def run_follow_up_reminder_job() -> dict[str, int]:
    summary = {
        "follow_ups_checked": 0,
        "due_follow_ups": 0,
        "notifications_created": 0,
        "duplicates_skipped": 0,
        "unassigned_skipped": 0,
    }
    with engine.begin() as connection:
        connection.execute(text(
            f"SELECT pg_advisory_xact_lock({REMINDER_JOB_LOCK})"))
        terminal_status_ids = get_terminal_status_ids(connection)
        due_followups = get_due_followups(connection, terminal_status_ids)
        summary["follow_ups_checked"] = len(due_followups)
        summary["due_follow_ups"] = len(due_followups)

        for follow_up in due_followups:
            sales_person = get_active_sales_person(
                connection, follow_up["lead_id"])
            if sales_person is None:
                summary["unassigned_skipped"] += 1
                continue
            if reminder_already_sent(connection, follow_up["follow_id"]):
                summary["duplicates_skipped"] += 1
                continue
            notification_id = create_followup_reminder(
                connection, follow_up, sales_person)
            summary["notifications_created"] += 1
            logger.info(
                "Follow-Up %s reminder notification %s created for "
                "Sales Person %s (reminder time %s)",
                follow_up["follow_id"],
                notification_id,
                sales_person["sales_person_id"],
                _format_datetime(follow_up["effective_reminder_time"]),
            )
    return summary


def main() -> None:
    try:
        summary = run_follow_up_reminder_job()
    except Exception:
        logger.exception("Follow-Up reminder job failed")
        raise
    logger.info("Follow-Up reminder job completed: %s", summary)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    main()
