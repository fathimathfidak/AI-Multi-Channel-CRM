from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import backend.whatsapp_followups as whatsapp_followups


class Result:
    def __init__(self, rows=(), row=None):
        self.rows = list(rows)
        self.row = row

    def mappings(self):
        return self

    def all(self):
        return self.rows

    def first(self):
        return self.row


class FollowupStore:
    def __init__(self, *, started_at, due_at, stage=1):
        self.sequences = [{
            "sequence_id": 1,
            "lead_id": 101,
            "sales_person_id": 22,
            "trigger_message_id": "wamid.trigger-1",
            "started_at": started_at,
            "status": "active",
        }]
        self.stages = [{
            "stage_id": stage,
            "sequence_id": 1,
            "stage": stage,
            "due_at": due_at,
            "status": "pending",
            "attempts": 0,
            "attempted_at": None,
            "provider_message_id": None,
            "reason": None,
        }]
        self.latest_inbound_at = None
        self.latest_inbound_message_id = None
        self.assignment_is_active = True

    @contextmanager
    def begin(self):
        yield FollowupConnection(self)


class FollowupConnection:
    def __init__(self, store):
        self.store = store

    def execute(self, statement, params=None):
        sql = str(statement)
        params = params or {}
        if "SELECT stage.stage_id" in sql:
            rows = []
            for stage in self.store.stages:
                sequence = self.store.sequences[0]
                if (
                    stage["status"] == "pending"
                    and sequence["status"] == "active"
                    and stage["due_at"] <= params["now"]
                    and (
                        params["after_due_at"] is None
                        or (
                            stage["due_at"],
                            stage["stage_id"],
                        ) > (
                            params["after_due_at"],
                            params["after_stage_id"],
                        )
                    )
                ):
                    rows.append({
                        "stage_id": stage["stage_id"],
                        "sequence_id": sequence["sequence_id"],
                        "stage": stage["stage"],
                        "due_at": stage["due_at"],
                        "lead_id": sequence["lead_id"],
                        "sales_person_id": sequence["sales_person_id"],
                        "trigger_message_id": sequence["trigger_message_id"],
                        "started_at": sequence["started_at"],
                        "latest_inbound_at": self.store.latest_inbound_at,
                        "latest_inbound_message_id": (
                            self.store.latest_inbound_message_id
                        ),
                        "assignment_is_active": (
                            self.store.assignment_is_active
                        ),
                    })
            return Result(rows=rows[:params["batch_size"]])

        if "SET status = 'unknown'" in sql and "attempted_at <=" in sql:
            changed = []
            for stage in self.store.stages:
                if (
                    stage["status"] == "processing"
                    and stage["attempted_at"] <= params["stale_before"]
                ):
                    stage.update({
                        "status": "unknown",
                        "reason": "stale_processing_claim_outcome_unknown",
                    })
                    changed.append((stage["stage_id"],))
            return Result(rows=changed)

        if "SET status = 'cancelled'" in sql:
            for stage in self.store.stages:
                if (
                    stage["sequence_id"] == params["sequence_id"]
                    and stage["status"] in {"pending", "processing"}
                ):
                    stage.update({
                        "status": "cancelled",
                        "reason": params["reason"],
                    })
            sequence = self.store.sequences[0]
            if sequence["sequence_id"] == params["sequence_id"]:
                sequence["status"] = "cancelled"
            return Result()

        if "SET status = 'processing'" in sql:
            stage = next(
                item for item in self.store.stages
                if item["stage_id"] == params["stage_id"]
            )
            if stage["status"] == "pending":
                stage["status"] = "processing"
                stage["attempted_at"] = params["now"]
                stage["attempts"] += 1
            return Result()

        if "RETURNING stage" in sql:
            stage = next(
                item for item in self.store.stages
                if item["stage_id"] == params["stage_id"]
            )
            if stage["status"] != "processing":
                return Result()
            stage.update({
                "status": params["status"],
                "provider_message_id": params["provider_message_id"],
                "reason": params["reason"],
            })
            if params["status"] == "sent":
                return Result(row=(stage["stage"],))
            return Result(row=(stage["stage"],))

        if "SET status = 'completed'" in sql:
            self.store.sequences[0]["status"] = "completed"
            return Result()

        raise AssertionError(f"Unexpected follow-up SQL: {sql}")


def test_due_stage_is_deferred_without_a_production_sender(monkeypatch):
    now = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
    store = FollowupStore(
        started_at=now - timedelta(hours=24),
        due_at=now - timedelta(seconds=1),
    )
    monkeypatch.setattr(whatsapp_followups, "engine", store)

    result = whatsapp_followups.run_whatsapp_followup_job(now=now)

    assert result["due_checked"] == 1
    assert result["deferred_outbound_disabled"] == 1
    assert whatsapp_followups.FOLLOWUP_OUTBOUND_SENDING_ENABLED is False
    assert store.stages[0]["status"] == "pending"
    assert store.sequences[0]["status"] == "active"


def test_not_yet_due_stage_is_not_processed(monkeypatch):
    now = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
    store = FollowupStore(
        started_at=now - timedelta(hours=23),
        due_at=now + timedelta(hours=1),
    )
    monkeypatch.setattr(whatsapp_followups, "engine", store)

    result = whatsapp_followups.run_whatsapp_followup_job(now=now)

    assert result["due_checked"] == 0
    assert store.stages[0]["status"] == "pending"


def test_test_sender_acceptance_is_idempotent(monkeypatch):
    now = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
    store = FollowupStore(
        started_at=now - timedelta(hours=24),
        due_at=now - timedelta(seconds=1),
    )
    calls = []

    def mock_sender(stage):
        calls.append(stage["stage_id"])
        return "wamid.mock-followup-1"

    first = whatsapp_followups._run_whatsapp_followup_job_with_test_sender(
        mock_sender,
        engine_instance=store,
        now=now,
    )
    second = whatsapp_followups._run_whatsapp_followup_job_with_test_sender(
        mock_sender,
        engine_instance=store,
        now=now,
    )

    assert first["test_sends_accepted"] == 1
    assert second["due_checked"] == 0
    assert calls == [1]
    assert store.stages[0]["status"] == "sent"
    assert store.stages[0]["provider_message_id"] == "wamid.mock-followup-1"


def test_uncertain_test_send_is_marked_unknown_and_not_retried():
    now = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
    store = FollowupStore(
        started_at=now - timedelta(hours=24),
        due_at=now - timedelta(seconds=1),
    )
    calls = []

    def uncertain_sender(_stage):
        calls.append(1)
        raise TimeoutError("simulated uncertain provider result")

    first = whatsapp_followups._run_whatsapp_followup_job_with_test_sender(
        uncertain_sender,
        engine_instance=store,
        now=now,
    )
    second = whatsapp_followups._run_whatsapp_followup_job_with_test_sender(
        uncertain_sender,
        engine_instance=store,
        now=now,
    )

    assert first["test_sends_unknown"] == 1
    assert second["due_checked"] == 0
    assert calls == [1]
    assert store.stages[0]["status"] == "unknown"


def test_stale_processing_claim_becomes_unknown_not_retried(monkeypatch):
    now = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
    store = FollowupStore(
        started_at=now - timedelta(hours=24),
        due_at=now - timedelta(minutes=20),
    )
    store.stages[0].update({
        "status": "processing",
        "attempts": 1,
        "attempted_at": now - timedelta(minutes=20),
    })
    monkeypatch.setattr(whatsapp_followups, "engine", store)

    result = whatsapp_followups.run_whatsapp_followup_job(now=now)

    assert result["stale_claims_marked_unknown"] == 1
    assert result["due_checked"] == 0
    assert store.stages[0]["status"] == "unknown"


def test_reply_invalidates_due_stage_before_mock_sending():
    now = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
    store = FollowupStore(
        started_at=now - timedelta(hours=24),
        due_at=now - timedelta(seconds=1),
    )
    store.latest_inbound_at = now - timedelta(minutes=1)
    store.latest_inbound_message_id = "wamid.customer-reply"
    calls = []

    result = whatsapp_followups._run_whatsapp_followup_job_with_test_sender(
        lambda _stage: calls.append(1) or "wamid.mock-followup-2",
        engine_instance=store,
        now=now,
    )

    assert result["cancelled_replied"] == 1
    assert calls == []
    assert store.sequences[0]["status"] == "cancelled"
    assert store.stages[0]["status"] == "cancelled"
