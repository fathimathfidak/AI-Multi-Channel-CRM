"""Database-backed reminders for newly assigned leads."""

import logging

from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert

from backend.database import (
    assignment_reminders_table,
    engine,
    lead_assignments_table,
    notification_table,
    notification_types_table,
    users_table,
)


logger = logging.getLogger(__name__)
NOTIFICATION_TYPE_NAME = "assignment_reminder"
BATCH_SIZE = 100
REMINDER_COPY = {
    "call": (
        "Call the customer",
        "Call the customer about the assigned lead.",
    ),
    "email_message": (
        "Email/message the customer",
        "Email or message the customer about the assigned lead.",
    ),
}


def _due_reminders_statement():
    return (
        select(assignment_reminders_table)
        .where(
            assignment_reminders_table.c.status == "pending",
            assignment_reminders_table.c.due_at <= text("CURRENT_TIMESTAMP"),
        )
        .order_by(
            assignment_reminders_table.c.due_at,
            assignment_reminders_table.c.reminder_id,
        )
        .limit(BATCH_SIZE)
        .with_for_update(skip_locked=True)
    )


def _assignment_statement(assignment_id: int, *, lock: bool = True):
    current_assignment = lead_assignments_table.alias(
        "current_active_assignment"
    )
    current_assignment_id = (
        select(current_assignment.c.id)
        .where(
            current_assignment.c.lead_id == lead_assignments_table.c.lead_id,
            current_assignment.c.unassigned_at.is_(None),
        )
        .order_by(
            current_assignment.c.assigned_at.desc(),
            current_assignment.c.id.desc(),
        )
        .limit(1)
        .scalar_subquery()
    )
    statement = (
        select(
            lead_assignments_table.c.id,
            lead_assignments_table.c.lead_id,
            lead_assignments_table.c.user_id,
            lead_assignments_table.c.assigned_at,
            lead_assignments_table.c.unassigned_at,
            current_assignment_id.label("current_assignment_id"),
            users_table.c.status.label("sales_person_status"),
            users_table.c.user_type_id.label("sales_person_type"),
        )
        .select_from(
            lead_assignments_table.join(
                users_table,
                lead_assignments_table.c.user_id == users_table.c.user_id,
            )
        )
        .where(lead_assignments_table.c.id == assignment_id)
    )
    return statement.with_for_update() if lock else statement


def run_assignment_reminders_job() -> dict[str, int]:
    summary = {
        "due_reminders_checked": 0,
        "notifications_created": 0,
        "already_created": 0,
        "reassigned_cancelled": 0,
    }
    with engine.begin() as connection:
        notification_type_id = connection.execute(
            select(notification_types_table.c.id).where(
                notification_types_table.c.name == NOTIFICATION_TYPE_NAME
            )
        ).scalar_one_or_none()
        if notification_type_id is None:
            raise RuntimeError(
                "Assignment reminder migration is not applied"
            )

        reminders = connection.execute(
            _due_reminders_statement()
        ).mappings().all()
        summary["due_reminders_checked"] = len(reminders)

        for reminder in reminders:
            assignment = connection.execute(
                _assignment_statement(reminder["assignment_id"])
            ).mappings().first()
            if (
                assignment is None
                or assignment["unassigned_at"] is not None
                or assignment["current_assignment_id"]
                != assignment["id"]
                or assignment["lead_id"] != reminder["lead_id"]
                or assignment["user_id"] != reminder["sales_person_id"]
                or assignment["sales_person_status"] != 1
                or assignment["sales_person_type"] != 3
            ):
                connection.execute(
                    update(assignment_reminders_table)
                    .where(
                        assignment_reminders_table.c.reminder_id
                        == reminder["reminder_id"]
                    )
                    .values(status="cancelled")
                )
                summary["reassigned_cancelled"] += 1
                continue

            title, message = REMINDER_COPY[reminder["stage_key"]]
            result = connection.execute(
                postgres_insert(notification_table)
                .values(
                    sales_person_id=reminder["sales_person_id"],
                    lead_id=reminder["lead_id"],
                    task_id=None,
                    follow_up_id=None,
                    assignment_reminder_id=reminder["reminder_id"],
                    type=notification_type_id,
                    title=title,
                    message=message,
                    is_read=False,
                    read_at=None,
                    created_datetime=text("CURRENT_TIMESTAMP"),
                )
                .on_conflict_do_nothing(
                    index_elements=[
                        notification_table.c.assignment_reminder_id
                    ]
                )
            )
            connection.execute(
                update(assignment_reminders_table)
                .where(
                    assignment_reminders_table.c.reminder_id
                    == reminder["reminder_id"]
                )
                .values(
                    status="delivered",
                    delivered_at=text("CURRENT_TIMESTAMP"),
                )
            )
            if result.rowcount:
                summary["notifications_created"] += 1
            else:
                summary["already_created"] += 1
    return summary


def main() -> None:
    try:
        summary = run_assignment_reminders_job()
    except Exception:
        logger.exception("Assignment reminder job failed")
        raise
    logger.info("Assignment reminder job completed: %s", summary)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
