from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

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
        if self.row is not None:
            return self.row
        return self.rows[0] if self.rows else None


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
            "phone": "+14155550101",
            "canonical_phone": "+14155550101",
            "campaign_id": 5,
        }]
        self.latest_inbound_at = None
        self.latest_inbound_message_id = None
        self.assignment_is_active = True
        self.suppression_is_active = False
        self.globally_opted_out = False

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
                expected_status = (
                    "processing"
                    if "stage.status = 'processing'" in sql
                    else "pending"
                )
                if (
                    stage["status"] == expected_status
                    and sequence["status"] == "active"
                    and (
                        "WHERE stage.stage_id = :stage_id" not in sql
                        or stage["stage_id"] == params["stage_id"]
                    )
                    and (
                        expected_status == "processing"
                        or (
                            stage["due_at"] <= params["now"]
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
                        )
                    )
                ):
                    rows.append({
                        "stage_id": stage["stage_id"],
                        "sequence_id": sequence["sequence_id"],
                        "stage": stage["stage"],
                        "due_at": stage["due_at"],
                        "stage_status": stage["status"],
                        "lead_id": sequence["lead_id"],
                        "sales_person_id": sequence["sales_person_id"],
                        "campaign_id": sequence.get("campaign_id", 5),
                        "trigger_message_id": sequence["trigger_message_id"],
                        "started_at": sequence["started_at"],
                        "latest_inbound_at": self.store.latest_inbound_at,
                        "latest_inbound_message_id": (
                            self.store.latest_inbound_message_id
                        ),
                        "assignment_is_active": (
                            self.store.assignment_is_active
                        ),
                        "suppression_is_active": (
                            self.store.suppression_is_active
                        ),
                        "globally_opted_out": (
                            self.store.globally_opted_out
                        ),
                        "phone": stage.get("phone", "+14155550101"),
                        "canonical_phone": stage.get(
                            "canonical_phone",
                            "+14155550101",
                        ),
                    })
            return Result(rows=rows[:params.get("batch_size", 1)])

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
                return Result(row=(stage["stage_id"],))
            return Result()

        if "SET status = 'skipped'" in sql:
            stage = next(
                item for item in self.store.stages
                if item["stage_id"] == params["stage_id"]
            )
            if stage["status"] in {"pending", "processing"}:
                stage["status"] = "skipped"
                stage["reason"] = params["reason"]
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
                "template_name": params["template_name"],
                "template_language": params["template_language"],
                "template_approval_reference": (
                    params["template_approval_reference"]
                ),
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
    monkeypatch.setenv(
        "WHATSAPP_FOLLOWUP_OUTBOUND_SENDING_ENABLED",
        "false",
    )
    monkeypatch.setenv("WHATSAPP_FOLLOWUP_TEST_MODE_ENABLED", "false")

    result = whatsapp_followups.run_whatsapp_followup_job(now=now)

    assert result["due_checked"] == 1
    assert result["deferred_outbound_disabled"] == 1
    assert not whatsapp_followups.whatsapp_followup_outbound_enabled()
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
        started_at=now - timedelta(hours=22),
        due_at=now - timedelta(seconds=1),
    )
    store.latest_inbound_at = now - timedelta(hours=23)
    monkeypatch.setattr(
        whatsapp_followups,
        "check_customer_followup_permission",
        lambda *_args: SimpleNamespace(allowed=True, reason="consented"),
    )
    monkeypatch.setattr(
        whatsapp_followups,
        "whatsapp_followup_text",
        lambda _stage: "A test follow-up",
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

    assert first["sends_accepted"] == 1
    assert second["due_checked"] == 0
    assert calls == [1]
    assert store.stages[0]["status"] == "sent"
    assert store.stages[0]["provider_message_id"] == "wamid.mock-followup-1"


def test_uncertain_test_send_is_marked_unknown_and_not_retried(monkeypatch):
    now = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
    store = FollowupStore(
        started_at=now - timedelta(hours=22),
        due_at=now - timedelta(seconds=1),
    )
    store.latest_inbound_at = now - timedelta(hours=23)
    monkeypatch.setattr(
        whatsapp_followups,
        "check_customer_followup_permission",
        lambda *_args: SimpleNamespace(allowed=True, reason="consented"),
    )
    monkeypatch.setattr(
        whatsapp_followups,
        "whatsapp_followup_text",
        lambda _stage: "A test follow-up",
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

    assert first["sends_unknown"] == 1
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


def test_due_stage_uses_configured_text_only_in_open_service_window(monkeypatch):
    now = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(
        whatsapp_followups,
        "whatsapp_followup_text",
        lambda stage: f"Stage {stage} test text",
    )
    stage = {
        "stage_id": 1,
        "stage": 1,
        "latest_inbound_at": now - timedelta(hours=23),
    }

    payload, template = whatsapp_followups._build_followup_message(
        stage,
        now=now,
    )

    assert payload == {
        "type": "text",
        "text": {
            "preview_url": False,
            "body": "Stage 1 test text",
        },
    }
    assert template is None


def test_closed_service_window_requires_exact_currently_approved_template(
    monkeypatch,
):
    import backend.staff as staff

    now = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
    template_components = [
        {"type": "BODY", "text": "Hi {{1}}"},
    ]
    monkeypatch.setattr(
        whatsapp_followups,
        "whatsapp_followup_template",
        lambda _stage: {
            "name": "follow_up",
            "language": "en",
            "approval_reference": "meta-template-123",
            "components": [{"type": "body", "parameters": [
                {"type": "text", "text": "Internal Test"},
            ]}],
        },
    )
    monkeypatch.setattr(
        staff,
        "_approved_whatsapp_templates",
        lambda: [{
            "name": "follow_up",
            "language": "en",
            "status": "APPROVED",
            "components": template_components,
        }],
    )
    stage = {
        "stage_id": 1,
        "stage": 1,
        "latest_inbound_at": now - timedelta(hours=25),
    }

    payload, template = whatsapp_followups._build_followup_message(
        stage,
        now=now,
    )

    assert payload["type"] == "template"
    assert payload["template"]["name"] == "follow_up"
    assert payload["template"]["language"] == {"code": "en"}
    assert template == {
        "name": "follow_up",
        "language": "en",
        "approval_reference": "meta-template-123",
    }


def test_closed_service_window_skips_when_template_is_not_approved(
    monkeypatch,
):
    import backend.staff as staff

    now = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(
        whatsapp_followups,
        "whatsapp_followup_template",
        lambda _stage: {
            "name": "follow_up",
            "language": "en",
            "approval_reference": "meta-template-123",
            "components": [],
        },
    )
    monkeypatch.setattr(staff, "_approved_whatsapp_templates", lambda: [])
    stage = {
        "stage_id": 1,
        "stage": 1,
        "latest_inbound_at": now - timedelta(hours=25),
    }

    try:
        whatsapp_followups._build_followup_message(stage, now=now)
    except whatsapp_followups.FollowupStageSkip as error:
        assert error.reason == "configured_template_not_approved"
    else:
        raise AssertionError("An unapproved template must not be sent")


def test_closed_service_window_skips_invalid_template_parameters(
    monkeypatch,
):
    import backend.staff as staff

    now = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(
        whatsapp_followups,
        "whatsapp_followup_template",
        lambda _stage: {
            "name": "follow_up",
            "language": "en",
            "approval_reference": "meta-template-123",
            "components": [],
        },
    )
    monkeypatch.setattr(
        staff,
        "_approved_whatsapp_templates",
        lambda: [{
            "name": "follow_up",
            "language": "en",
            "status": "APPROVED",
            "components": [{
                "type": "BODY",
                "text": "Hi {{1}}",
            }],
        }],
    )
    stage = {
        "stage_id": 1,
        "stage": 1,
        "latest_inbound_at": now - timedelta(hours=25),
    }

    try:
        whatsapp_followups._build_followup_message(stage, now=now)
    except whatsapp_followups.FollowupStageSkip as error:
        assert error.reason == "template_parameters_invalid"
    else:
        raise AssertionError("Invalid template parameters must not be sent")


def test_test_mode_sends_only_to_allowlisted_internal_recipient(
    monkeypatch,
):
    now = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
    store = FollowupStore(
        started_at=now - timedelta(hours=22),
        due_at=now - timedelta(seconds=1),
    )
    store.latest_inbound_at = now - timedelta(hours=23)
    monkeypatch.setattr(whatsapp_followups, "engine", store)
    monkeypatch.setattr(
        whatsapp_followups,
        "check_customer_followup_permission",
        lambda *_args: SimpleNamespace(allowed=True, reason="consented"),
    )
    monkeypatch.setattr(
        whatsapp_followups,
        "whatsapp_followup_text",
        lambda _stage: "Internal test follow-up",
    )
    monkeypatch.setenv("WHATSAPP_FOLLOWUP_TEST_MODE_ENABLED", "true")
    monkeypatch.setenv("WHATSAPP_FOLLOWUP_TEST_LEAD_IDS", "101")
    monkeypatch.setenv(
        "WHATSAPP_FOLLOWUP_TEST_PHONE_NUMBERS",
        "+14155550101",
    )
    monkeypatch.setenv(
        "WHATSAPP_FOLLOWUP_OUTBOUND_SENDING_ENABLED",
        "false",
    )
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "fake-token-for-test")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "fake-phone-id")
    monkeypatch.setenv("WHATSAPP_GRAPH_API_VERSION", "v23.0")

    class Response:
        ok = True
        status_code = 200

        @staticmethod
        def json():
            return {"messages": [{"id": "wamid.fake-test-send"}]}

    requests = []
    monkeypatch.setattr(
        whatsapp_followups.requests,
        "post",
        lambda *args, **kwargs: (
            requests.append((args, kwargs)) or Response()
        ),
    )

    result = whatsapp_followups.run_whatsapp_followup_job(now=now)

    assert result["sends_accepted"] == 1
    assert len(requests) == 1
    assert requests[0][1]["json"]["to"] == "14155550101"
    assert requests[0][1]["json"]["text"]["body"] == (
        "Internal test follow-up"
    )
    assert store.stages[0]["status"] == "sent"


def test_meta_rejections_and_uncertain_responses_are_never_retried(
    monkeypatch,
):
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "fake-token-for-test")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "fake-phone-id")
    monkeypatch.setenv("WHATSAPP_GRAPH_API_VERSION", "v23.0")
    stage = {
        "stage_id": 1,
        "lead_id": 101,
        "recipient_phone": "+14155550101",
        "outbound_payload": {
            "type": "text",
            "text": {"preview_url": False, "body": "Internal test"},
        },
    }

    class Response:
        def __init__(self, *, ok, status_code, body):
            self.ok = ok
            self.status_code = status_code
            self.body = body

        def json(self):
            return self.body

    cases = (
        (Response(
            ok=False,
            status_code=400,
            body={"error": {"message": "Synthetic rejection"}},
        ), "failed"),
        (Response(
            ok=False,
            status_code=503,
            body={"error": {"message": "Synthetic timeout"}},
        ), "unknown"),
        (Response(
            ok=True,
            status_code=200,
            body={"messages": []},
        ), "unknown"),
    )
    for response, expected_outcome in cases:
        monkeypatch.setattr(
            whatsapp_followups.requests,
            "post",
            lambda *_args, _response=response, **_kwargs: _response,
        )
        try:
            whatsapp_followups._send_whatsapp_followup_stage(stage)
        except whatsapp_followups.FollowupSendFailure as error:
            assert error.outcome == expected_outcome
        else:
            raise AssertionError("Unconfirmed Meta responses must not succeed")


def test_test_mode_cancels_non_allowlisted_recipient_without_sending(
    monkeypatch,
):
    now = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
    store = FollowupStore(
        started_at=now - timedelta(hours=22),
        due_at=now - timedelta(seconds=1),
    )
    store.latest_inbound_at = now - timedelta(hours=23)
    monkeypatch.setattr(whatsapp_followups, "engine", store)
    monkeypatch.setenv("WHATSAPP_FOLLOWUP_TEST_MODE_ENABLED", "true")
    monkeypatch.setenv("WHATSAPP_FOLLOWUP_TEST_LEAD_IDS", "101")
    monkeypatch.setenv(
        "WHATSAPP_FOLLOWUP_TEST_PHONE_NUMBERS",
        "+14155550999",
    )
    requests = []
    monkeypatch.setattr(
        whatsapp_followups.requests,
        "post",
        lambda *args, **kwargs: requests.append((args, kwargs)),
    )

    result = whatsapp_followups.run_whatsapp_followup_job(now=now)

    assert result["sends_accepted"] == 0
    assert result["deferred_test_mode_allowlist"] == 1
    assert result["cancelled_unassigned"] == 0
    assert requests == []
    assert store.sequences[0]["status"] == "active"
    assert store.stages[0]["status"] == "pending"


def test_short_delay_is_applied_only_to_allowlisted_test_leads(monkeypatch):
    class LeadResult:
        def mappings(self):
            return self

        @staticmethod
        def first():
            return {
                "canonical_phone": "+14155550101",
                "phone": "+14155550101",
            }

    class LeadConnection:
        @staticmethod
        def execute(_statement, _params):
            return LeadResult()

    monkeypatch.setenv("WHATSAPP_FOLLOWUP_TEST_MODE_ENABLED", "true")
    monkeypatch.setenv("WHATSAPP_FOLLOWUP_TEST_LEAD_IDS", "101")
    monkeypatch.setenv(
        "WHATSAPP_FOLLOWUP_TEST_PHONE_NUMBERS",
        "+14155550101",
    )
    monkeypatch.setenv("WHATSAPP_FOLLOWUP_TEST_DELAY_SECONDS", "90")

    assert whatsapp_followups._followup_delays(
        LeadConnection(),
        101,
    ) == (timedelta(seconds=90), timedelta(seconds=180))

    monkeypatch.setenv("WHATSAPP_FOLLOWUP_TEST_LEAD_IDS", "102")
    assert whatsapp_followups._followup_delays(
        LeadConnection(),
        101,
    ) == whatsapp_followups.FOLLOWUP_DELAYS

    monkeypatch.setenv("WHATSAPP_FOLLOWUP_TEST_MODE_ENABLED", "false")
    monkeypatch.setenv("WHATSAPP_FOLLOWUP_TEST_LEAD_IDS", "101")
    assert whatsapp_followups._followup_delays(
        LeadConnection(),
        101,
    ) == whatsapp_followups.FOLLOWUP_DELAYS


def test_latest_inbound_lookup_orders_by_effective_verified_timestamp():
    sql = str(whatsapp_followups._due_stages_statement())

    assert (
        "ORDER BY COALESCE( message.provider_event_at, "
        "message.ingested_at ) DESC" in " ".join(sql.split())
    )


def test_suppression_and_global_opt_out_cancel_due_sequences():
    now = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
    suppressed = FollowupStore(
        started_at=now - timedelta(hours=24),
        due_at=now - timedelta(seconds=1),
    )
    suppressed.suppression_is_active = True
    sent = []

    result = whatsapp_followups._run_whatsapp_followup_job_with_test_sender(
        lambda _stage: sent.append(1) or "wamid.never-sent",
        engine_instance=suppressed,
        now=now,
    )

    assert result["cancelled_suppressed"] == 1
    assert sent == []
    assert suppressed.sequences[0]["status"] == "cancelled"

    opted_out = FollowupStore(
        started_at=now - timedelta(hours=24),
        due_at=now - timedelta(seconds=1),
    )
    opted_out.globally_opted_out = True
    result = whatsapp_followups._run_whatsapp_followup_job_with_test_sender(
        lambda _stage: sent.append(1) or "wamid.never-sent",
        engine_instance=opted_out,
        now=now,
    )

    assert result["cancelled_opted_out"] == 1
    assert sent == []
    assert opted_out.sequences[0]["status"] == "cancelled"


def test_inactive_assignment_and_denied_campaign_permission_prevent_sends(
    monkeypatch,
):
    now = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
    sent = []
    unassigned = FollowupStore(
        started_at=now - timedelta(hours=24),
        due_at=now - timedelta(seconds=1),
    )
    unassigned.assignment_is_active = False

    result = whatsapp_followups._run_whatsapp_followup_job_with_test_sender(
        lambda _stage: sent.append(1) or "wamid.never-sent",
        engine_instance=unassigned,
        now=now,
    )
    assert result["cancelled_unassigned"] == 1
    assert sent == []
    assert unassigned.sequences[0]["status"] == "cancelled"

    denied = FollowupStore(
        started_at=now - timedelta(hours=24),
        due_at=now - timedelta(seconds=1),
    )
    monkeypatch.setattr(
        whatsapp_followups,
        "check_customer_followup_permission",
        lambda *_args: SimpleNamespace(
            allowed=False,
            reason="campaign_not_approved",
        ),
    )
    result = whatsapp_followups._run_whatsapp_followup_job_with_test_sender(
        lambda _stage: sent.append(1) or "wamid.never-sent",
        engine_instance=denied,
        now=now,
    )
    assert result["sends_accepted"] == 0
    assert sent == []
    assert denied.sequences[0]["status"] == "cancelled"
