"""Temporary read-and-notify test for one due Follow-Up.

Run from the repository root with:
    .venv/Scripts/python.exe -m backend.follow_up_reminder_notification_test
"""

from datetime import datetime
from typing import Any

from sqlalchemy import Date, case, cast, insert, select, text

from backend.database import (
    engine,
    follow_up_status_table,
    follow_ups_table,
    lead_assignments_table,
    leads_table,
    notification_table,
    users_table,
)


NOTIFICATION_TYPE = 2
NOTIFICATION_TITLE = "Follow-Up Reminder"
NOTIFICATION_MESSAGE = (
    "Reminder: You have a follow-up scheduled "
    "for this lead."
)


def _format_datetime(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    return str(value)


def _effective_reminder_time():
    return case(
        (
            follow_ups_table.c.f_next_datetime.is_not(None),
            follow_ups_table.c.f_next_datetime,
        ),
        else_=follow_ups_table.c.f_datetime,
    ).label("effective_reminder_time")


def _due_follow_up_statement():
    effective_reminder_time = _effective_reminder_time()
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
            .join(
                lead_assignments_table,
                (lead_assignments_table.c.lead_id
                 == follow_ups_table.c.f_lead_id)
                & lead_assignments_table.c.unassigned_at.is_(None),
            )
            .join(
                users_table,
                (users_table.c.user_id == lead_assignments_table.c.user_id)
                & (users_table.c.user_type_id == 3)
                & (users_table.c.status == 1),
            )
        )
        .where(
            effective_reminder_time <= text("CURRENT_TIMESTAMP"),
            ~follow_up_status_table.c.name.ilike("completed"),
            ~follow_up_status_table.c.name.ilike("cancelled"),
        )
        .order_by(follow_ups_table.c.follow_id)
        .limit(1)
    )


def _duplicate_notification_statement(sales_person_id: int, lead_id: int):
    return select(notification_table.c.n_id).where(
        notification_table.c.sales_person_id == sales_person_id,
        notification_table.c.lead_id == lead_id,
        notification_table.c.type == NOTIFICATION_TYPE,
        notification_table.c.title == NOTIFICATION_TITLE,
        cast(notification_table.c.created_datetime, Date)
        == cast(text("CURRENT_TIMESTAMP"), Date),
    ).limit(1)


def main() -> None:
    print("FOLLOW-UP REMINDER NOTIFICATION TEST")

    with engine.begin() as connection:
        row = connection.execute(_due_follow_up_statement()).mappings().first()
        if row is None:
            print("No due Follow-Ups detected.")
            print("Notification created: NO")
            return

        sales_person_id = row["sales_person_id"]
        lead_id = row["lead_id"]
        sales_person_name = " ".join(
            part for part in (
                row["sales_person_first_name"],
                row["sales_person_last_name"],
            ) if part
        )

        print(f"Follow-Up ID: {row['follow_id']}")
        print(f"Lead ID: {lead_id}")
        print(f"Lead Name: {row['lead_name']}")
        print(f"Sales Person ID: {sales_person_id}")
        print(f"Sales Person: {sales_person_name}")
        print(
            "Reminder Time: "
            f"{_format_datetime(row['effective_reminder_time'])}"
        )
        print(f"Status: {row['status_name']}")

        duplicate = connection.execute(
            _duplicate_notification_statement(sales_person_id, lead_id)
        ).first()
        if duplicate is not None:
            print("Notification already exists today: YES")
            print("No new notification created.")
            return

        result = connection.execute(insert(notification_table).values(
            sales_person_id=sales_person_id,
            lead_id=lead_id,
            task_id=None,
            type=NOTIFICATION_TYPE,
            title=NOTIFICATION_TITLE,
            message=NOTIFICATION_MESSAGE,
            is_read=False,
            read_at=None,
            created_datetime=text("CURRENT_TIMESTAMP"),
        ))
        notification_id = result.inserted_primary_key[0]
        print("Notification already exists today: NO")
        print("Notification created: YES")
        print(f"Notification ID: {notification_id}")
        print(f"Notification Type: {NOTIFICATION_TYPE}")
        print(f"Notification Title: {NOTIFICATION_TITLE}")
        print(f"Notification Message: {NOTIFICATION_MESSAGE}")
        print(f"Notification Sales Person ID: {sales_person_id}")
        print(f"Notification Lead ID: {lead_id}")
        print("Notification Task ID: NULL")
        print("Notification Is Read: FALSE")


if __name__ == "__main__":
    main()
