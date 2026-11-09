"""Explicitly reschedule pending assignment reminders from assignment time."""

import argparse
import json
import logging
from datetime import timedelta

from sqlalchemy import select, update

from backend.assignment_reminders import _assignment_statement
from backend.database import (
    assignment_reminders_table,
    engine,
    notification_table,
)


logger = logging.getLogger(__name__)
TRANSITION_OFFSETS = {"call": 1440, "email_message": 2880}


def configured_database_target() -> str:
    url = engine.url
    host = url.host or "localhost"
    port = url.port or 5432
    username = url.username or "<unset>"
    database = url.database or "<unset>"
    return f"{database}@{host}:{port}/{username}"


def reschedule_pending_reminders(*, apply_changes: bool = False) -> dict:
    offsets = TRANSITION_OFFSETS
    summary = {
        "mode": "apply" if apply_changes else "dry-run",
        "pending_examined": 0,
        "eligible": 0,
        "updated": 0,
        "unchanged": 0,
        "skipped_inactive_or_reassigned": 0,
        "skipped_existing_notification": 0,
        "eligible_by_stage": {stage: 0 for stage in offsets},
    }
    transaction = engine.begin() if apply_changes else engine.connect()
    with transaction as connection:
        pending_statement = (
            select(assignment_reminders_table)
            .where(
                assignment_reminders_table.c.status == "pending",
                assignment_reminders_table.c.stage_key.in_(tuple(offsets)),
            )
            .order_by(assignment_reminders_table.c.reminder_id)
        )
        if apply_changes:
            pending_statement = pending_statement.with_for_update()
        pending = connection.execute(
            pending_statement
        ).mappings().all()
        summary["pending_examined"] = len(pending)

        for reminder in pending:
            assignment = connection.execute(
                _assignment_statement(
                    reminder["assignment_id"],
                    lock=apply_changes,
                )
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
                summary["skipped_inactive_or_reassigned"] += 1
                continue

            existing_notification = connection.execute(
                select(notification_table.c.n_id)
                .where(
                    notification_table.c.assignment_reminder_id
                    == reminder["reminder_id"]
                )
                .limit(1)
            ).first()
            if existing_notification is not None:
                summary["skipped_existing_notification"] += 1
                continue

            expected_due_at = assignment["assigned_at"] + timedelta(
                minutes=offsets[reminder["stage_key"]]
            )
            if reminder["due_at"] == expected_due_at:
                summary["unchanged"] += 1
                continue

            summary["eligible"] += 1
            summary["eligible_by_stage"][reminder["stage_key"]] += 1
            if not apply_changes:
                continue

            result = connection.execute(
                update(assignment_reminders_table)
                .where(
                    assignment_reminders_table.c.reminder_id
                    == reminder["reminder_id"],
                    assignment_reminders_table.c.status == "pending",
                )
                .values(due_at=expected_due_at)
            )
            if result.rowcount == 1:
                summary["updated"] += 1

    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Report or explicitly reschedule valid pending assignment "
            "reminders from their original assignment timestamps."
        )
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Persist the rescheduling. Without this flag, only report.",
    )
    parser.add_argument(
        "--confirm-target",
        help=(
            "Required with --apply. Must exactly match the configured "
            "database@host:port/username target."
        ),
    )
    args = parser.parse_args()
    target = configured_database_target()
    if args.apply and args.confirm_target != target:
        parser.error(
            "--apply requires --confirm-target to exactly match "
            f"the configured target: {target}"
        )
    try:
        summary = reschedule_pending_reminders(apply_changes=args.apply)
    except Exception:
        logger.exception("Assignment reminder rescheduling failed")
        raise
    print(json.dumps({"database_target": target, **summary}, indent=2, sort_keys=True))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
