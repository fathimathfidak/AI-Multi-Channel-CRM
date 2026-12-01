"""Retired entry point for automatic assignment reminder delivery."""

import logging

from sqlalchemy import select

from backend.database import (
    lead_assignments_table,
    users_table,
)


logger = logging.getLogger(__name__)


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
    logger.info("Automatic assignment reminders are disabled")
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
