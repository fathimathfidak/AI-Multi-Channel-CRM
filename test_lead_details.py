from datetime import datetime, timedelta, timezone
from contextlib import nullcontext
import sqlite3
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import IntegrityError

from backend.database import (
    follow_ups_table,
    follow_up_purpose_table,
    follow_up_status_table,
    follow_up_types_table,
)
from backend import lead_details
from backend.lead_details import _ensure_intro_followup


@pytest.fixture
def followup_connection():
    test_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"detect_types": sqlite3.PARSE_DECLTYPES},
    )
    with test_engine.begin() as connection:
        connection.connection.driver_connection.create_function(
            "pg_advisory_xact_lock", 2, lambda _namespace, _key: None
        )
        connection.execute(text(
            """
            CREATE TABLE follow_up_types (
                follow_up_type_id INTEGER PRIMARY KEY,
                name TEXT NOT NULL
            )
            """
        ))
        connection.execute(text(
            """
            CREATE TABLE follow_up_status (
                follow_up_status_id INTEGER PRIMARY KEY,
                name TEXT NOT NULL
            )
            """
        ))
        connection.execute(text(
            """
            CREATE TABLE follow_up_purpose (
                follow_up_purpose_id INTEGER PRIMARY KEY,
                name TEXT NOT NULL
            )
            """
        ))
        connection.execute(text(
            """
            CREATE TABLE follow_ups (
                follow_id INTEGER PRIMARY KEY AUTOINCREMENT,
                f_lead_id INTEGER NOT NULL,
                f_datetime TIMESTAMP NOT NULL,
                f_type INTEGER NOT NULL,
                f_status INTEGER NOT NULL,
                f_notes TEXT,
                f_next_datetime TIMESTAMP,
                f_purpose INTEGER NOT NULL,
                created_by INTEGER NOT NULL,
                f_created_at TIMESTAMP NOT NULL
            )
            """
        ))
        connection.execute(text(
            """
            CREATE TABLE notification_table (
                n_id INTEGER PRIMARY KEY,
                follow_up_id INTEGER,
                type INTEGER,
                title TEXT
            )
            """
        ))
        connection.execute(
            follow_up_status_table.insert(),
            [
                {"follow_up_status_id": 1, "name": "Assigned"},
                {"follow_up_status_id": 2, "name": "Pending"},
                {"follow_up_status_id": 3, "name": "Completed"},
                {"follow_up_status_id": 4, "name": "Overdue"},
            ],
        )
        connection.execute(
            follow_up_purpose_table.insert(),
            [
                {"follow_up_purpose_id": 1, "name": "New Enquiry"},
                {"follow_up_purpose_id": 2, "name": "Quotation"},
            ],
        )
        connection.execute(
            follow_up_types_table.insert(),
            [
                {
                    "follow_up_type_id": type_id,
                    "name": "CALL" if type_id == 1 else f"Existing {type_id}",
                }
                for type_id in range(1, 14)
            ],
        )
        yield connection
    test_engine.dispose()


def test_previous_intro_values_fail_required_purpose_and_creator(
    followup_connection,
):
    with pytest.raises(IntegrityError):
        followup_connection.execute(
            follow_ups_table.insert().values(
                f_lead_id=41,
                f_datetime=datetime(2026, 11, 27, 8, 0),
                f_type=14,
                f_status=2,
                f_purpose=None,
                created_by=None,
                f_created_at=datetime(2026, 11, 27, 8, 0),
            )
        )


def test_intro_followup_uses_new_enquiry_and_authenticated_creator(
    followup_connection,
):
    _ensure_intro_followup(followup_connection, lead_id=41, creator_id=77)

    row = followup_connection.execute(text(
        """
        SELECT followup.f_type, followup.f_status, followup.f_purpose,
               purpose.name AS purpose_name, followup.created_by,
               followup.f_notes
        FROM follow_ups AS followup
        JOIN follow_up_purpose AS purpose
          ON purpose.follow_up_purpose_id = followup.f_purpose
        """
    )).mappings().one()

    assert row["f_type"] == 14
    assert row["f_status"] == 2
    assert row["f_purpose"] == 1
    assert row["purpose_name"] == "New Enquiry"
    assert row["created_by"] == 77
    assert '"_manual_crm_followup": false' in row["f_notes"]


def test_scheduled_datetime_is_normalized_to_utc():
    local_time = datetime(
        2026, 11, 28, 16, 0, tzinfo=timezone(timedelta(hours=5, minutes=30))
    )

    assert lead_details._scheduled_at_utc_naive(local_time) == datetime(
        2026, 11, 28, 10, 30
    )


def test_repeated_intro_creation_is_idempotent_and_locked(
    followup_connection,
):
    lock_calls = []
    followup_connection.connection.driver_connection.create_function(
        "pg_advisory_xact_lock",
        2,
        lambda namespace, key: lock_calls.append((namespace, key)),
    )

    _ensure_intro_followup(followup_connection, lead_id=41, creator_id=77)
    _ensure_intro_followup(followup_connection, lead_id=41, creator_id=77)

    count = followup_connection.execute(
        text("SELECT COUNT(*) FROM follow_ups WHERE f_lead_id = 41")
    ).scalar_one()
    assert count == 1
    assert lock_calls == [
        (20261127, 41),
        (20261126, 0),
        (20261127, 41),
    ]


@pytest.mark.parametrize(
    ("handler", "is_salesperson"),
    [
        (lead_details.admin_lead_details, False),
        (lead_details.salesperson_lead_details, True),
    ],
)
def test_detail_routes_use_authenticated_user_as_intro_creator(
    followup_connection,
    monkeypatch,
    handler,
    is_salesperson,
):
    class TestEngine:
        def begin(self):
            return nullcontext(followup_connection)

    monkeypatch.setattr(lead_details, "engine", TestEngine())
    monkeypatch.setattr(
        lead_details,
        "_lead_detail",
        lambda _connection, lead_id: {"lead_id": lead_id},
    )
    monkeypatch.setattr(
        lead_details,
        "_followups",
        lambda _connection, _lead_id: [],
    )
    if is_salesperson:
        monkeypatch.setattr(
            lead_details,
            "_require_salesperson_ownership",
            lambda *_args: None,
        )

    handler(41, {"user_id": 77})

    created_by = followup_connection.execute(
        text("SELECT created_by FROM follow_ups WHERE f_lead_id = 41")
    ).scalar_one()
    assert created_by == 77


def test_followup_edit_reschedules_and_recalculates_status(
    followup_connection,
    monkeypatch,
):
    fixed_now = datetime(2026, 11, 27, 12, 0)
    original_scheduled = datetime(2026, 11, 26, 12, 0)
    followup_id = int(followup_connection.execute(
        follow_ups_table.insert().values(
            f_lead_id=41,
            f_datetime=original_scheduled,
            f_type=1,
            f_status=2,
            f_notes='{"points_to_discuss":"Original points","summary_of_discussion":"Original summary"}',
            f_next_datetime=None,
            f_purpose=1,
            created_by=77,
            f_created_at=fixed_now,
        )
    ).inserted_primary_key[0])

    class TestEngine:
        def begin(self):
            return nullcontext(followup_connection)

    monkeypatch.setattr(lead_details, "engine", TestEngine())
    monkeypatch.setattr(lead_details, "_utc_naive", lambda: fixed_now)
    followup_connection.execute(text(
        """
        INSERT INTO notification_table (n_id, follow_up_id, type, title)
        VALUES (1, :follow_up_id, 2, 'Follow-Up Reminder')
        """
    ), {"follow_up_id": followup_id})

    future_scheduled = datetime(2026, 11, 29, 15, 30)
    updated = lead_details._update_followup(
        41,
        followup_id,
        lead_details.FollowUpUpdate(
            title="Updated Call",
            scheduled_at=future_scheduled,
            points_to_discuss="Updated points",
            summary_of_discussion="Updated summary",
            completed=False,
        ),
        user_id=77,
        admin=True,
    )
    row = followup_connection.execute(
        select(
            follow_ups_table.c.f_datetime,
            follow_ups_table.c.f_next_datetime,
            follow_ups_table.c.f_status,
        ).where(follow_ups_table.c.follow_id == followup_id)
    ).mappings().one()

    assert updated["title"] == "Updated Call"
    expected_future_utc = datetime(2026, 11, 29, 10, 0)
    assert updated["scheduled_at"] == expected_future_utc
    assert updated["status"] == "Pending"
    assert row["f_datetime"] == original_scheduled
    assert row["f_next_datetime"] == expected_future_utc
    assert row["f_status"] == 2
    assert followup_connection.execute(text(
        "SELECT COUNT(*) FROM notification_table WHERE follow_up_id = :id"
    ), {"id": followup_id}).scalar_one() == 0

    completed = lead_details._update_followup(
        41,
        followup_id,
        lead_details.FollowUpUpdate(completed=True),
        user_id=77,
        admin=True,
    )
    assert completed["status"] == "Completed"
    assert completed["completed"] is True

    past_scheduled = datetime(2026, 11, 26, 15, 30)
    overdue = lead_details._update_followup(
        41,
        followup_id,
        lead_details.FollowUpUpdate(
            scheduled_at=past_scheduled,
            completed=False,
        ),
        user_id=77,
        admin=True,
    )
    assert overdue["scheduled_at"] == datetime(2026, 11, 26, 10, 0)
    assert overdue["status"] == "Overdue"


def test_reassigning_to_current_salesperson_does_not_create_history_or_notice(
    monkeypatch,
):
    class Result:
        def __init__(self, row):
            self.row = row

        def first(self):
            return self.row

    class Connection:
        def __init__(self):
            self.rows = iter((
                SimpleNamespace(lead_id=41),
                SimpleNamespace(user_id=77),
                SimpleNamespace(id=9, user_id=77),
            ))
            self.statements = []

        def execute(self, statement, *_args, **_kwargs):
            self.statements.append(statement)
            return Result(next(self.rows))

    connection = Connection()

    class TestEngine:
        def begin(self):
            return nullcontext(connection)

    monkeypatch.setattr(lead_details, "engine", TestEngine())

    result = lead_details.reassign_lead(
        41,
        lead_details.ReassignmentInput(salesperson_id=77),
        {"user_id": 1},
    )

    assert result == {"lead_id": 41, "salesperson_id": 77}
    assert len(connection.statements) == 3
