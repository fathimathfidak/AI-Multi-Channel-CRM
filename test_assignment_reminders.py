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


def test_assignment_reminder_worker_is_disabled(monkeypatch):
    class UnexpectedEngine:
        def begin(self):
            raise AssertionError("Disabled reminders must not query the database")

    monkeypatch.setattr(reminders, "engine", UnexpectedEngine(), raising=False)

    assert reminders.run_assignment_reminders_job() == {
        "due_reminders_checked": 0,
        "notifications_created": 0,
        "already_created": 0,
        "reassigned_cancelled": 0,
    }


def test_assignment_is_locked_while_reassignment_is_checked():
    statement = reminders._assignment_statement(12)
    assert statement._for_update_arg is not None
    assert "FOR UPDATE" in str(statement)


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
    monkeypatch.setattr(
        sys, "argv", ["reschedule_assignment_reminders", *arguments])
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
    namespace = {
        "task": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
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
    namespace = {
        "task": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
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
            reminder_id = statement.compile(
            ).params["assignment_reminder_id_1"]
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
