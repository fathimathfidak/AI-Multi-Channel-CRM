"""Read-only scheduled-job test for due Business Manager Follow-Ups.

Run from the repository root with:
    python -m backend.follow_up_reminder_test
"""

from datetime import datetime
from typing import Any

from sqlalchemy import case, select, text

from backend.database import (
    engine,
    follow_up_status_table,
    follow_ups_table,
    lead_assignments_table,
    leads_table,
    users_table,
)


TERMINAL_STATUSES = {"completed", "cancelled"}


def _format_datetime(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    return str(value)


def _comparison_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, datetime):
        return value
    return value.replace(tzinfo=None)


def _follow_up_detection_statement():
    effective_reminder_time = case(
        (
            follow_ups_table.c.f_next_datetime.is_not(None),
            follow_ups_table.c.f_next_datetime,
        ),
        else_=follow_ups_table.c.f_datetime,
    ).label("effective_reminder_time")

    active_assignment = (
        (lead_assignments_table.c.lead_id == follow_ups_table.c.f_lead_id)
        & lead_assignments_table.c.unassigned_at.is_(None)
    )
    active_sales_person = (
        (users_table.c.user_id == lead_assignments_table.c.user_id)
        & (users_table.c.user_type_id == 3)
        & (users_table.c.status == 1)
    )

    return (
        select(
            follow_ups_table.c.follow_id,
            follow_ups_table.c.f_lead_id.label("lead_id"),
            leads_table.c.name.label("lead_name"),
            follow_up_status_table.c.name.label("status_name"),
            effective_reminder_time,
            users_table.c.user_id.label("sales_person_id"),
            users_table.c.first_name.label("sales_person_first_name"),
            users_table.c.last_name.label("sales_person_last_name"),
        )
        .select_from(
            follow_ups_table
            .join(
                follow_up_status_table,
                follow_ups_table.c.f_status
                == follow_up_status_table.c.follow_up_status_id,
            )
            .join(
                leads_table,
                follow_ups_table.c.f_lead_id == leads_table.c.lead_id,
            )
            .outerjoin(lead_assignments_table, active_assignment)
            .outerjoin(users_table, active_sales_person)
        )
        .order_by(follow_ups_table.c.follow_id)
    )


def main() -> None:
    checked = 0
    due_follow_ups: list[dict[str, Any]] = []
    terminal_skipped = 0

    with engine.connect() as connection:
        database_now = connection.execute(
            select(text("CURRENT_TIMESTAMP"))
        ).scalar_one()
        database_now = _comparison_datetime(database_now)
        rows = connection.execute(
            _follow_up_detection_statement()).mappings().all()

    for row in rows:
        checked += 1
        status_name = str(row["status_name"])
        if status_name.strip().lower() in TERMINAL_STATUSES:
            terminal_skipped += 1
            continue

        reminder_time = _comparison_datetime(row["effective_reminder_time"])
        if reminder_time is None or reminder_time > database_now:
            continue

        due_follow_ups.append(row)

    resolved_sales_persons = 0

    print("REMINDER TEST")
    if not due_follow_ups:
        print("No due Follow-Ups detected.")

    for row in due_follow_ups:
        first_name = row["sales_person_first_name"]
        last_name = row["sales_person_last_name"]
        sales_person_name = " ".join(
            part for part in (first_name, last_name) if part
        )
        if row["sales_person_id"] is not None:
            resolved_sales_persons += 1
        else:
            sales_person_name = "UNRESOLVED"

        print(f"Follow-Up ID: {row['follow_id']}")
        print(f"Lead ID: {row['lead_id']}")
        print(f"Lead Name: {row['lead_name']}")
        print(f"Sales Person ID: {row['sales_person_id'] or 'UNRESOLVED'}")
        print(f"Sales Person: {sales_person_name}")
        print(
            "Reminder Time: "
            f"{_format_datetime(row['effective_reminder_time'])}"
        )
        print(f"Status: {row['status_name']}")
        print("RESULT: Reminder candidate detected")
        print()

    print(f"Follow-Ups checked: {checked}")
    print(f"Due Follow-Ups found: {len(due_follow_ups)}")
    print(f"Completed/Cancelled Follow-Ups skipped: {terminal_skipped}")
    print(f"Sales Persons resolved: {resolved_sales_persons}")


if __name__ == "__main__":
    main()
