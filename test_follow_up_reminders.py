from datetime import datetime
from types import SimpleNamespace

import backend.follow_up_reminders as reminders
from sqlalchemy.dialects import postgresql


DUE_ROW = {
    "follow_id": 8,
    "lead_id": 83,
    "lead_name": "Test Lead Six",
    "f_status": 1,
    "effective_reminder_time": datetime(2026, 9, 18, 13, 19),
}
SALES_ROW = {
    "sales_person_id": 19,
    "first_name": "Sales",
    "last_name": "Person",
}


class Result:
    def __init__(self, rows=None, primary_key=None):
        self.rows = rows or []
        self.inserted_primary_key = primary_key or [71]

    def mappings(self): return self
    def all(self): return self.rows
    def first(self): return self.rows[0] if self.rows else None
    def scalars(self): return self


class StatementConnection:
    def __init__(self, rows=None, sales_row=None, notification_rows=None):
        self.rows = rows or []
        self.sales_row = sales_row or SALES_ROW
        self.notification_rows = notification_rows or []
        self.statements = []
        self.inserts = []

    def __enter__(self): return self
    def __exit__(self, *_args): return False

    def execute(self, statement):
        self.statements.append(statement)
        sql = str(statement)
        if getattr(statement, "is_insert", False):
            self.inserts.append(statement)
            return Result(primary_key=[71])
        if "follow_ups.follow_id" in sql:
            return Result(rows=self.rows)
        if "follow_up_status" in sql:
            return Result(rows=[(4,), (5,)])
        if "lead_assignments" in sql:
            return Result(rows=[self.sales_row])
        if "notification_table" in sql:
            return Result(rows=self.notification_rows)
        if "follow_ups" in sql:
            return Result(rows=self.rows)
        return Result()


class TransactionEngine:
    def __init__(self, connection):
        self.connection = connection

    def begin(self): return self.connection


def test_due_follow_up_creates_reminder(monkeypatch):
    connection = StatementConnection(rows=[DUE_ROW])
    monkeypatch.setattr(reminders, "engine", TransactionEngine(connection))
    summary = reminders.run_follow_up_reminder_job()
    assert summary["notifications_created"] == 1
    assert connection.inserts[0].compile().params["follow_up_id"] == 8


def test_same_follow_up_skips_existing_reminder(monkeypatch):
    connection = StatementConnection(rows=[DUE_ROW])
    connection.rows = [DUE_ROW]
    original_execute = connection.execute

    def execute(statement):
        if "notification_table" in str(statement):
            return Result(rows=[(71,)])
        return original_execute(statement)

    connection.execute = execute
    monkeypatch.setattr(reminders, "engine", TransactionEngine(connection))
    summary = reminders.run_follow_up_reminder_job()
    assert summary["duplicates_skipped"] == 1
    assert connection.inserts == []


def test_multiple_follow_ups_keep_follow_up_identity():
    connection = StatementConnection(
        rows=[DUE_ROW, {**DUE_ROW, "follow_id": 9}])
    rows = reminders.get_due_followups(connection, {4, 5})
    assert [row["follow_id"] for row in rows] == [8, 9]
    assert "f_next_datetime" in str(connection.statements[-1])


def test_completed_follow_up_status_is_excluded():
    connection = StatementConnection()
    reminders.get_due_followups(connection, {4})
    sql = str(connection.statements[-1])
    assert "f_status NOT IN" in sql


def test_cancelled_follow_up_status_is_excluded():
    connection = StatementConnection()
    reminders.get_due_followups(connection, {5})
    assert "f_status NOT IN" in str(connection.statements[-1])


def test_future_follow_up_query_requires_due_time():
    connection = StatementConnection()
    reminders.get_due_followups(connection, set())
    assert "CURRENT_TIMESTAMP" in str(connection.statements[-1])


def test_reminder_is_scheduled_exactly_ten_minutes_before_followup():
    sql = str(
        reminders.effective_reminder_time().compile(
            dialect=postgresql.dialect()
        )
    )
    assert "INTERVAL '10 minutes'" in sql
    assert "coalesce" in sql.lower()


def test_due_window_uses_utc_and_only_includes_reminders_at_or_after_due_time():
    connection = StatementConnection()
    reminders.get_due_followups(connection, set())
    sql = str(connection.statements[-1])
    assert "timezone('UTC', CURRENT_TIMESTAMP)" in sql
    assert "INTERVAL '10 minutes'" in sql
    assert "coalesce" in sql.lower()


def test_due_window_keeps_marked_and_unmarked_schedules_on_separate_paths():
    connection = StatementConnection()
    reminders.get_due_followups(connection, set())
    sql = str(connection.statements[-1])

    assert "crm_timestamp_metadata" in sql
    assert "timestamp_metadata.convention = 'utc-v1'" in sql
    assert sql.count(
        "FROM public.crm_timestamp_metadata AS timestamp_metadata"
    ) == 4
    assert "timezone('UTC', CURRENT_TIMESTAMP)" in sql


def test_reminder_write_opts_in_only_its_transaction():
    connection = StatementConnection()
    connection.dialect = SimpleNamespace(name="postgresql")
    reminders.create_followup_reminder(connection, DUE_ROW, SALES_ROW)

    assert str(connection.statements[0]) == (
        "SET LOCAL crm.timestamp_convention = 'utc-v1'"
    )
    assert "crm.timestamp_transaction_id" in str(connection.statements[1])
    assert connection.inserts


def test_followup_created_less_than_ten_minutes_before_due_is_eligible():
    connection = StatementConnection()
    reminders.get_due_followups(connection, set())
    sql = str(connection.statements[-1])
    assert "f_created_at" not in sql
    assert '_manual_crm_followup": true' in sql


def test_next_datetime_takes_precedence():
    connection = StatementConnection()
    reminders.get_due_followups(connection, set())
    sql = str(connection.statements[-1])
    assert "coalesce(follow_ups.f_next_datetime, follow_ups.f_datetime)" in sql.lower()


def test_current_active_sales_person_is_resolved():
    connection = StatementConnection()
    sales_person = reminders.get_active_sales_person(connection, 83)
    assert sales_person["sales_person_id"] == 19
    sql = str(connection.statements[-1])
    assert "unassigned_at IS NULL" in sql
    assert "user_type_id" in sql


def test_reassignment_uses_new_active_sales_person():
    connection = StatementConnection(
        sales_row={**SALES_ROW, "sales_person_id": 24})
    sales_person = reminders.get_active_sales_person(connection, 83)
    assert sales_person["sales_person_id"] == 24


def test_existing_notifications_remain_valid():
    assert reminders.notification_table.c.task_id.nullable is True
    assert reminders.notification_table.c.follow_up_id.nullable is True
    assert reminders.notification_table.c.lead_id.nullable is True


def test_scheduler_restart_does_not_duplicate_follow_up_notification(monkeypatch):
    first_connection = StatementConnection(rows=[DUE_ROW])
    monkeypatch.setattr(
        reminders, "engine", TransactionEngine(first_connection)
    )
    first = reminders.run_follow_up_reminder_job()

    restarted_connection = StatementConnection(
        rows=[DUE_ROW],
        notification_rows=[(71,)],
    )
    monkeypatch.setattr(
        reminders, "engine", TransactionEngine(restarted_connection)
    )
    second = reminders.run_follow_up_reminder_job()

    assert first["notifications_created"] == 1
    assert second["duplicates_skipped"] == 1
    assert restarted_connection.inserts == []
