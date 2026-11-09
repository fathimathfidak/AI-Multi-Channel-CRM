from datetime import datetime, timedelta
from pathlib import Path
import os
import shutil
import subprocess
import sys

import pytest
import backend.assignment_reminders as reminders
import backend.reschedule_assignment_reminders as rescheduler


REMINDER_ROW = {
    "reminder_id": 54,
    "assignment_id": 12,
    "lead_id": 83,
    "sales_person_id": 19,
    "stage_key": "call",
    "due_at": datetime(2026, 10, 27, 10, 15),
    "status": "pending",
}
ACTIVE_ASSIGNMENT = {
    "id": 12,
    "lead_id": 83,
    "user_id": 19,
    "assigned_at": datetime(2026, 10, 26, 10, 0),
    "unassigned_at": None,
    "current_assignment_id": 12,
    "sales_person_status": 1,
    "sales_person_type": 3,
}


class Result:
    def __init__(self, rows=None, scalar=None, row=None, rowcount=1):
        self.rows = rows or []
        self.scalar = scalar
        self.row = row
        self.rowcount = rowcount

    def mappings(self):
        return self

    def all(self):
        return self.rows

    def first(self):
        return self.row or (self.rows[0] if self.rows else None)

    def scalar_one_or_none(self):
        return self.scalar


class ReminderConnection:
    def __init__(self, rows=None, assignment=None, insert_rowcount=1,
                 fail_insert=False):
        self.rows = rows or []
        self.assignment = assignment or ACTIVE_ASSIGNMENT
        self.insert_rowcount = insert_rowcount
        self.fail_insert = fail_insert
        self.statements = []
        self.inserts = []
        self.updates = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement):
        self.statements.append(statement)
        sql = str(statement)
        if statement.is_insert:
            self.inserts.append(statement)
            if self.fail_insert:
                raise RuntimeError("insert failed")
            return Result(rowcount=self.insert_rowcount)
        if statement.is_update:
            self.updates.append(statement)
            if "lead_assignment_reminders" in sql:
                values = statement.compile().params
                if values.get("status") == "delivered":
                    self.rows = []
            return Result()
        if "notification_types" in sql:
            return Result(scalar=4)
        if "lead_assignment_reminders" in sql:
            return Result(rows=self.rows)
        if "lead_assignments" in sql:
            return Result(rows=[self.assignment] if self.assignment else [])
        raise AssertionError(f"Unexpected query: {sql}")


class ReminderEngine:
    def __init__(self, connection):
        self.connection = connection

    def begin(self):
        return self.connection


def test_job_creates_persistent_in_app_notification(monkeypatch):
    connection = ReminderConnection(rows=[REMINDER_ROW])
    monkeypatch.setattr(reminders, "engine", ReminderEngine(connection))

    result = reminders.run_assignment_reminders_job()

    assert result == {
        "due_reminders_checked": 1,
        "notifications_created": 1,
        "already_created": 0,
        "reassigned_cancelled": 0,
    }
    params = connection.inserts[0].compile().params
    assert params["sales_person_id"] == 19
    assert params["lead_id"] == 83
    assert params["assignment_reminder_id"] == 54
    assert params["type"] == 4
    assert params["is_read"] is False
    assert params["title"] == "Call the customer"
    assert len(connection.updates) == 1
    assert connection.updates[0].compile().params["status"] == "delivered"


def test_second_stage_creates_email_message_notification(monkeypatch):
    connection = ReminderConnection(
        rows=[{**REMINDER_ROW, "stage_key": "email_message"}])
    monkeypatch.setattr(reminders, "engine", ReminderEngine(connection))

    reminders.run_assignment_reminders_job()

    params = connection.inserts[0].compile().params
    assert params["title"] == "Email/message the customer"
    assert params["message"] == (
        "Email or message the customer about the assigned lead."
    )


def test_repeated_job_runs_do_not_create_a_second_notification(monkeypatch):
    connection = ReminderConnection(rows=[REMINDER_ROW])
    monkeypatch.setattr(reminders, "engine", ReminderEngine(connection))

    first = reminders.run_assignment_reminders_job()
    second = reminders.run_assignment_reminders_job()

    assert first["notifications_created"] == 1
    assert second["due_reminders_checked"] == 0
    assert len(connection.inserts) == 1


def test_job_cancels_pending_stage_after_reassignment(monkeypatch):
    connection = ReminderConnection(
        rows=[REMINDER_ROW],
        assignment={**ACTIVE_ASSIGNMENT, "unassigned_at": datetime(2026, 10, 26)},
    )
    monkeypatch.setattr(reminders, "engine", ReminderEngine(connection))

    result = reminders.run_assignment_reminders_job()

    assert result["reassigned_cancelled"] == 1
    assert connection.inserts == []
    assert connection.updates[0].compile().params["status"] == "cancelled"


def test_job_cancels_pending_stage_for_inactive_salesperson(monkeypatch):
    connection = ReminderConnection(
        rows=[REMINDER_ROW],
        assignment={**ACTIVE_ASSIGNMENT, "sales_person_status": 0},
    )
    monkeypatch.setattr(reminders, "engine", ReminderEngine(connection))

    result = reminders.run_assignment_reminders_job()

    assert result["reassigned_cancelled"] == 1
    assert connection.inserts == []
    assert connection.updates[0].compile().params["status"] == "cancelled"


def test_job_cancels_pending_stage_for_superseded_active_assignment(monkeypatch):
    connection = ReminderConnection(
        rows=[REMINDER_ROW],
        assignment={**ACTIVE_ASSIGNMENT, "current_assignment_id": 13},
    )
    monkeypatch.setattr(reminders, "engine", ReminderEngine(connection))

    result = reminders.run_assignment_reminders_job()

    assert result["reassigned_cancelled"] == 1
    assert connection.inserts == []


def test_unique_conflict_is_treated_as_already_created(monkeypatch):
    connection = ReminderConnection(rows=[REMINDER_ROW], insert_rowcount=0)
    monkeypatch.setattr(reminders, "engine", ReminderEngine(connection))

    result = reminders.run_assignment_reminders_job()

    assert result["already_created"] == 1
    assert connection.updates[0].compile().params["status"] == "delivered"
    assert "ON CONFLICT (assignment_reminder_id) DO NOTHING" in str(
        connection.inserts[0]
    )


def test_due_claim_skips_rows_locked_by_another_worker():
    statement = reminders._due_reminders_statement()
    assert statement._for_update_arg.skip_locked is True
    assert "CURRENT_TIMESTAMP" in str(statement)
    assert "status = :status_1" in str(statement)


def test_assignment_is_locked_while_reassignment_is_checked():
    statement = reminders._assignment_statement(12)
    assert statement._for_update_arg is not None
    assert "FOR UPDATE" in str(statement)


def test_failed_notification_insert_propagates_for_job_retry(monkeypatch):
    connection = ReminderConnection(rows=[REMINDER_ROW], fail_insert=True)
    monkeypatch.setattr(reminders, "engine", ReminderEngine(connection))

    try:
        reminders.run_assignment_reminders_job()
    except RuntimeError as error:
        assert str(error) == "insert failed"
    else:
        raise AssertionError("The failed insert must not be reported as success")


def test_schema_uses_unique_stage_and_notification_keys():
    migration = Path(
        "backend/alembic/versions/20261026_17_assignment_reminders.py"
    ).read_text(encoding="utf-8")
    assert "UNIQUE (assignment_id, stage_key)" in migration
    assert "uq_notification_assignment_reminder" in migration
    assert "CREATE TABLE public.lead_assignment_reminders" in migration
    assert "pg_get_serial_sequence('public.notification_types', 'id')" in migration
    assert "MAX(id)::bigint" in migration
    assert "FROM public.notification_types_id_seq" in migration
    assert "ON CONFLICT (name) DO NOTHING" in migration


def test_intervals_are_configurable_and_validated(monkeypatch):
    from backend.config import assignment_reminder_intervals

    monkeypatch.setenv("ASSIGNMENT_CALL_REMINDER_MINUTES", "1440")
    monkeypatch.setenv("ASSIGNMENT_MESSAGE_REMINDER_MINUTES", "2880")
    assert assignment_reminder_intervals() == (1440, 2880)

    monkeypatch.setenv("ASSIGNMENT_CALL_REMINDER_MINUTES", "0")
    try:
        assignment_reminder_intervals()
    except RuntimeError as error:
        assert "positive integers" in str(error)
    else:
        raise AssertionError("Zero-minute intervals must be rejected")


def test_production_interval_defaults(monkeypatch):
    monkeypatch.delenv("ASSIGNMENT_CALL_REMINDER_MINUTES", raising=False)
    monkeypatch.delenv("ASSIGNMENT_MESSAGE_REMINDER_MINUTES", raising=False)

    from backend.config import assignment_reminder_intervals

    assert assignment_reminder_intervals() == (1440, 2880)


def test_rescheduler_target_confirmation_excludes_credentials():
    assert rescheduler.configured_database_target() == (
        "meta_lead_test_db@127.0.0.1:5432/postgres"
    )
    assert "password" not in rescheduler.configured_database_target().lower()


@pytest.mark.parametrize(
    "arguments",
    [
        ["--apply"],
        ["--apply", "--confirm-target", "wrong-db@127.0.0.1:5432/postgres"],
    ],
)
def test_rescheduler_apply_requires_matching_target(monkeypatch, arguments):
    monkeypatch.setattr(sys, "argv", ["reschedule_assignment_reminders", *arguments])
    with pytest.raises(SystemExit) as error:
        rescheduler.main()
    assert error.value.code == 2


def run_runner(python_executable, module, log_file, *, env=None):
    powershell = shutil.which("powershell.exe")
    if powershell is None:
        pytest.skip("Windows PowerShell is not available")
    runner = Path("scripts/Run-AssignmentReminders.ps1").resolve()
    return subprocess.run(
        [
            powershell,
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(runner),
            "-PythonExecutable",
            str(python_executable),
            "-WorkerModule",
            module,
            "-LogFile",
            str(log_file),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
        check=False,
    )


def preview_task_xml(delay_seconds=0):
    powershell = shutil.which("powershell.exe")
    if powershell is None:
        pytest.skip("Windows PowerShell is not available")
    registration_script = Path(
        "scripts/Register-AssignmentRemindersTask.ps1"
    ).resolve()
    return subprocess.run(
        [
            powershell,
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(registration_script),
            "-TaskUser",
            "TEST\\ReminderWorker",
            "-PreviewXml",
            "-PreviewDelaySeconds",
            str(delay_seconds),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_registration_preview_has_boot_and_explicit_daily_minute_schedule():
    import xml.etree.ElementTree as ET

    result = preview_task_xml()

    assert result.returncode == 0, result.stderr
    namespace = {"task": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
    task = ET.fromstring(result.stdout)
    boot_trigger = task.find("task:Triggers/task:BootTrigger", namespace)
    calendar_trigger = task.find(
        "task:Triggers/task:CalendarTrigger", namespace
    )
    assert boot_trigger is not None
    assert boot_trigger.find("task:Repetition", namespace) is None
    assert calendar_trigger is not None
    start_boundary = datetime.fromisoformat(calendar_trigger.findtext(
        "task:StartBoundary", namespaces=namespace
    ))
    assert start_boundary.second == 0
    assert start_boundary > datetime.now() + timedelta(minutes=4)
    assert calendar_trigger.findtext(
        "task:ScheduleByDay/task:DaysInterval", namespaces=namespace
    ) == "1"
    assert calendar_trigger.findtext(
        "task:Repetition/task:Interval", namespaces=namespace
    ) == "PT1M"
    assert calendar_trigger.findtext(
        "task:Repetition/task:Duration", namespaces=namespace
    ) == "P1D"
    assert task.findtext(
        "task:Settings/task:MultipleInstancesPolicy", namespaces=namespace
    ) == "IgnoreNew"
    assert task.findtext(
        "task:Settings/task:StartWhenAvailable", namespaces=namespace
    ) == "true"
    action = task.find("task:Actions/task:Exec", namespace)
    assert action is not None
    assert action.findtext("task:WorkingDirectory", namespaces=namespace) == (
        "D:\\Meta-Lead-Test"
    )
    assert (
        action.findtext("task:Arguments", namespaces=namespace)
        == '-NoProfile -NonInteractive -File '
        '"D:\\Meta-Lead-Test\\scripts\\Run-AssignmentReminders.ps1"'
    )
    assert task.findtext(
        "task:Settings/task:RestartOnFailure/task:Interval",
        namespaces=namespace,
    ) == "PT1M"
    assert task.findtext(
        "task:Settings/task:RestartOnFailure/task:Count", namespaces=namespace
    ) == "2"


def test_registration_preview_calculates_boundary_after_simulated_delay():
    import xml.etree.ElementTree as ET

    delay_seconds = 3
    result = preview_task_xml(delay_seconds=delay_seconds)

    assert result.returncode == 0, result.stderr
    namespace = {"task": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
    task = ET.fromstring(result.stdout)
    boundary_text = task.findtext(
        "task:Triggers/task:CalendarTrigger/task:StartBoundary",
        namespaces=namespace,
    )
    start_boundary = datetime.fromisoformat(boundary_text)
    # The boundary must still be at least five minutes away after the delay.
    assert start_boundary - datetime.now() >= timedelta(minutes=4, seconds=50)


def test_registration_script_requires_explicit_update_and_exports_backup():
    source = Path(
        "scripts/Register-AssignmentRemindersTask.ps1"
    ).read_text(encoding="utf-8-sig")
    assert "[switch]$UpdateExisting" in source
    assert "if ($null -ne $existingTask -and -not $UpdateExisting" in source
    assert "Export-ScheduledTask -TaskName $TaskName" in source
    assert "D:\\Meta-Lead-Test-Backups\\ScheduledTasks" in source
    assert "Register-ScheduledTask" in source
    password_prompt = source.index("-AsSecureString")
    boundary_calculation = source.rindex(
        "$boundaryTime = (Get-Date).AddMinutes(6)"
    )
    registration = source.index("Register-ScheduledTask")
    assert password_prompt < boundary_calculation < registration
    assert "[int]$PreviewDelaySeconds = 0" in source


def test_runner_captures_worker_streams_and_returns_worker_exit_code(tmp_path):
    fake_module = tmp_path / "worker_exit_7.py"
    fake_module.write_text(
        'print("worker stdout")\n'
        'import sys\n'
        'print("worker stderr", file=sys.stderr)\n'
        'raise SystemExit(7)\n',
        encoding="utf-8",
    )
    environment = os.environ.copy()
    prior_pythonpath = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = (
        str(tmp_path)
        if not prior_pythonpath
        else str(tmp_path) + os.pathsep + prior_pythonpath
    )
    log_file = tmp_path / "runner.log"

    result = run_runner(
        Path(".venv/Scripts/python.exe").resolve(),
        "worker_exit_7",
        log_file,
        env=environment,
    )

    assert result.returncode == 7
    log = log_file.read_text(encoding="utf-8-sig")
    assert "stdout: worker stdout" in log
    assert "stderr: worker stderr" in log
    assert "exit_code=7" in log


def test_runner_logs_real_python_exception_and_nonzero_exit(tmp_path):
    log_file = tmp_path / "runner.log"

    result = run_runner(
        Path(".venv/Scripts/python.exe").resolve(),
        "backend._missing_assignment_reminder_test_module",
        log_file,
    )

    assert result.returncode == 1
    log = log_file.read_text(encoding="utf-8-sig")
    assert "No module named backend._missing_assignment_reminder_test_module" in log
    assert "Failed to launch assignment reminder worker." not in log
    assert "exit_code=1" in log


def test_runner_logs_process_start_exception(tmp_path):
    log_file = tmp_path / "runner.log"

    result = run_runner(
        tmp_path / "missing-python.exe",
        "backend.assignment_reminders",
        log_file,
    )

    assert result.returncode == 1
    log = log_file.read_text(encoding="utf-8-sig")
    assert "Runner exception:" in log
    assert "exit_code=1" in log
    assert "Failed to launch assignment reminder worker." not in log


class RescheduleConnection:
    def __init__(self, rows, assignments=None, notification_ids=None):
        self.rows = rows
        self.assignments = assignments or {12: ACTIVE_ASSIGNMENT}
        self.notification_ids = notification_ids or set()
        self.updates = []
        self.statements = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement):
        self.statements.append(statement)
        sql = str(statement)
        if statement.is_update:
            self.updates.append(statement)
            params = statement.compile().params
            reminder_id = params["reminder_id_1"]
            for row in self.rows:
                if row["reminder_id"] == reminder_id:
                    row["due_at"] = params["due_at"]
            return Result(rowcount=1)
        if "lead_assignment_reminders" in sql:
            return Result(rows=self.rows)
        if "lead_assignments" in sql:
            assignment_id = statement.compile().params["id_1"]
            assignment = self.assignments.get(assignment_id)
            return Result(rows=[assignment] if assignment else [])
        if "notification_table" in sql:
            reminder_id = statement.compile().params["assignment_reminder_id_1"]
            return Result(row=(reminder_id,) if reminder_id in self.notification_ids else None)
        raise AssertionError(f"Unexpected query: {sql}")


class RescheduleEngine:
    def __init__(self, connection):
        self.connection = connection

    def begin(self):
        return self.connection

    def connect(self):
        return self.connection


def test_pending_reminders_reschedule_from_original_assignment_time(monkeypatch):
    rows = [
        {**REMINDER_ROW, "due_at": datetime(2026, 10, 26, 10, 15)},
        {
            **REMINDER_ROW,
            "reminder_id": 55,
            "stage_key": "email_message",
            "due_at": datetime(2026, 10, 26, 10, 30),
        },
    ]
    connection = RescheduleConnection(rows)
    monkeypatch.setattr(rescheduler, "engine", RescheduleEngine(connection))
    monkeypatch.setenv("ASSIGNMENT_CALL_REMINDER_MINUTES", "5")
    monkeypatch.setenv("ASSIGNMENT_MESSAGE_REMINDER_MINUTES", "10")

    report = rescheduler.reschedule_pending_reminders(apply_changes=True)

    assert report["eligible"] == 2
    assert report["updated"] == 2
    assert rows[0]["due_at"] == datetime(2026, 10, 27, 10, 0)
    assert rows[1]["due_at"] == datetime(2026, 10, 28, 10, 0)
    assert report["eligible_by_stage"] == {"call": 1, "email_message": 1}


def test_pending_rescheduler_is_idempotent(monkeypatch):
    rows = [{**REMINDER_ROW, "due_at": datetime(2026, 10, 26, 10, 15)}]
    connection = RescheduleConnection(rows)
    monkeypatch.setattr(rescheduler, "engine", RescheduleEngine(connection))

    first = rescheduler.reschedule_pending_reminders(apply_changes=True)
    second = rescheduler.reschedule_pending_reminders(apply_changes=True)

    assert first["updated"] == 1
    assert second["unchanged"] == 1
    assert len(connection.updates) == 1


def test_pending_rescheduler_skips_reassigned_and_notified_rows(monkeypatch):
    rows = [
        {**REMINDER_ROW, "due_at": datetime(2026, 10, 26, 10, 15)},
        {
            **REMINDER_ROW,
            "reminder_id": 55,
            "assignment_id": 13,
            "due_at": datetime(2026, 10, 26, 10, 15),
        },
        {
            **REMINDER_ROW,
            "reminder_id": 56,
            "assignment_id": 14,
            "due_at": datetime(2026, 10, 26, 10, 15),
        },
        {
            **REMINDER_ROW,
            "reminder_id": 57,
            "assignment_id": 15,
            "due_at": datetime(2026, 10, 26, 10, 15),
        },
    ]
    assignments = {
        12: ACTIVE_ASSIGNMENT,
        13: {**ACTIVE_ASSIGNMENT, "unassigned_at": datetime(2026, 10, 26)},
        14: ACTIVE_ASSIGNMENT,
        15: {**ACTIVE_ASSIGNMENT, "sales_person_status": 0},
    }
    connection = RescheduleConnection(
        rows,
        assignments=assignments,
        notification_ids={56},
    )
    monkeypatch.setattr(rescheduler, "engine", RescheduleEngine(connection))

    report = rescheduler.reschedule_pending_reminders(apply_changes=True)

    assert report["updated"] == 1
    assert report["skipped_inactive_or_reassigned"] == 2
    assert report["skipped_existing_notification"] == 1
    assert len(connection.updates) == 1


def test_pending_rescheduler_dry_run_does_not_update_rows(monkeypatch):
    rows = [{**REMINDER_ROW, "due_at": datetime(2026, 10, 26, 10, 15)}]
    connection = RescheduleConnection(rows)
    monkeypatch.setattr(rescheduler, "engine", RescheduleEngine(connection))

    report = rescheduler.reschedule_pending_reminders()

    assert report["mode"] == "dry-run"
    assert report["eligible"] == 1
    assert report["updated"] == 0
    assert connection.updates == []
    assert rows[0]["due_at"] == datetime(2026, 10, 26, 10, 15)
    assert all(
        statement._for_update_arg is None
        for statement in connection.statements
    )
    assert all(not statement.is_insert for statement in connection.statements)
    reminder_query = str(connection.statements[0])
    assert "status = :status_1" in reminder_query
    assert "stage_key IN" in reminder_query
