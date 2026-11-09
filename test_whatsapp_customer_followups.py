from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
from threading import Lock

import pytest

import backend.whatsapp_customer_followups as followups
from backend.config import (
    whatsapp_customer_followup_approved_template,
    whatsapp_customer_followup_settings,
)


NOW = datetime.now(timezone.utc)
CLAIM = {
    "sequence_id": 41,
    "lead_id": 83,
    "sales_person_id": 19,
    "campaign_id": 77,
    "started_at": NOW - timedelta(minutes=6),
    "stage_id": 54,
    "stage": 1,
}


class Result:
    def __init__(self, row=None, rows=None, scalar=None):
        self.row = row
        self.rows = rows or []
        self.scalar = scalar

    def mappings(self):
        return self

    def first(self):
        return self.row or (self.rows[0] if self.rows else None)

    def all(self):
        return self.rows

    def scalar_one(self):
        return self.scalar


class ClaimStore:
    def __init__(
        self,
        stage_status="pending",
        *,
        stage=1,
        first_stage_status="sent",
    ):
        self.lock = Lock()
        self.stage_status = stage_status
        self.stage = stage
        self.first_stage_status = first_stage_status


class ClaimTransaction:
    def __init__(self, store):
        self.store = store

    def __enter__(self):
        self.store.lock.acquire()
        return self

    def __exit__(self, *_args):
        self.store.lock.release()
        return False

    def execute(self, statement, params=None):
        sql = str(statement)
        if "FROM public.leads" in sql and "FOR UPDATE" in sql:
            return Result(row=(83,))
        if "JOIN public.whatsapp_customer_followup_stages" in sql:
            if self.store.stage_status != "pending":
                return Result()
            if (
                self.store.stage == 2
                and self.store.first_stage_status != "sent"
            ):
                return Result()
            return Result(row={**CLAIM, "stage": self.store.stage})
        if "SET status = 'processing'" in sql:
            self.store.stage_status = "processing"
            if self.store.stage == 1:
                self.store.first_stage_status = "processing"
            return Result()
        raise AssertionError(sql)


class ClaimEngine:
    def __init__(self, store):
        self.store = store

    def begin(self):
        return ClaimTransaction(self.store)


class FollowupConnection:
    def __init__(
        self,
        *,
        assignment_user=19,
        user_status=1,
        user_type=3,
        inbound_messages=None,
        inbound=NOW - timedelta(minutes=20),
        inbound_ingested_at=NOW - timedelta(minutes=20),
        latest_grant_at=None,
        service_window=True,
        stage=1,
        sequence_started_at=CLAIM["started_at"],
        first_stage_accepted_at=NOW - timedelta(minutes=11),
    ):
        self.assignment_user = assignment_user
        self.user_status = user_status
        self.user_type = user_type
        self.inbound_messages = inbound_messages
        self.inbound = inbound
        self.inbound_ingested_at = inbound_ingested_at
        self.latest_grant_at = latest_grant_at
        self.service_window = service_window
        self.sequence_started_at = sequence_started_at
        self.first_stage_accepted_at = first_stage_accepted_at
        self.unknown_event_since_sequence = False
        self.has_unknown_event = False
        self.stage = stage
        self.sequence_status = "active"
        self.stage_status = "processing"
        self.stage_provider_message_id = None
        self.stage_accepted_at = None
        self.transaction_depth = 0
        self.statements = []

    def __enter__(self):
        self.transaction_depth += 1
        return self

    def __exit__(self, *_args):
        self.transaction_depth -= 1
        return False

    def customer_reply(self):
        self.sequence_status = "cancelled"
        self.stage_status = "cancelled"

    def execute(self, statement, params=None):
        sql = str(statement)
        values = params or {}
        self.statements.append((sql, values))
        if (
            "FROM public.leads" in sql
            and "FOR UPDATE" in sql
            and "SELECT lead_id, canonical_phone" not in sql
        ):
            return Result(row=(83,))
        if "SELECT lead_id, canonical_phone" in sql:
            return Result(
                row={
                    "lead_id": 83,
                    "canonical_phone": "+14155552671",
                    "name": "Synthetic Customer",
                }
            )
        if "SELECT sequence_id, lead_id" in sql:
            return Result(row={
                "sequence_id": 41,
                "lead_id": 83,
                "sales_person_id": 19,
                "campaign_id": 77,
                "started_at": self.sequence_started_at,
                "status": self.sequence_status,
            })
        if "SELECT stage_id, stage, status" in sql:
            return Result(row={
                "stage_id": values["stage_id"],
                "stage": self.stage,
                "status": self.stage_status,
            })
        if "SELECT status" in sql and "whatsapp_customer_followup_sequences" in sql:
            return Result(row={"status": self.sequence_status})
        if "SELECT status" in sql and "whatsapp_customer_followup_stages" in sql:
            return Result(row={
                "status": self.stage_status,
                "provider_message_id": self.stage_provider_message_id,
                "accepted_at": self.stage_accepted_at,
            })
        if "SELECT assignment.user_id" in sql:
            if self.assignment_user is None:
                return Result()
            return Result(row={
                "user_id": self.assignment_user,
                "user_status": self.user_status,
                "user_type_id": self.user_type,
                "first_name": "Synthetic Salesperson",
            })
        if "SELECT business_display_name" in sql:
            return Result(row={
                "business_display_name": "Synthetic Test Business",
            })
        if "is_whatsapp_opt_out_message" in sql:
            messages = self.inbound_messages
            if messages is None:
                messages = [{
                    "messages": "Hi, I have a question about your service",
                    "message_datetime": NOW - timedelta(hours=1),
                }]
            opt_out_detected = any(
                _fake_opt_out_classification(row["messages"])
                and (
                    self.latest_grant_at is None
                    or row["message_datetime"] > self.latest_grant_at
                )
                for row in messages
            )
            return Result(scalar=opt_out_detected)
        if "SELECT accepted_at" in sql:
            return Result(row={"accepted_at": self.first_stage_accepted_at})
        if "MAX(message.provider_event_at)" in sql:
            self.inbound_query_values = values
            return Result(row={
                "latest_event_at": self.inbound,
                "unknown_event_since_sequence": (
                    self.unknown_event_since_sequence
                ),
                "has_unknown_event": self.has_unknown_event,
            })
        if "SELECT :latest_inbound >" in sql:
            return Result(scalar=self.service_window)
        if sql.lstrip().startswith("UPDATE "):
            if "SET status = 'sent'" in sql:
                self.stage_status = "sent"
                self.stage_provider_message_id = values.get(
                    "provider_message_id"
                )
                self.stage_accepted_at = values.get("accepted_at")
            elif "SET accepted_at = :accepted_at" in sql:
                self.stage_provider_message_id = values.get(
                    "provider_message_id"
                )
                self.stage_accepted_at = values.get("accepted_at")
            elif (
                "SET status = 'cancelled'" in sql
                and "stage_id" in values
            ):
                self.stage_status = "cancelled"
            elif (
                "SET status = :status" in sql
                and "whatsapp_customer_followup_stages" in sql
            ):
                self.stage_status = values["status"]
            elif (
                "SET status = :status" in sql
                and "whatsapp_customer_followup_sequences" in sql
            ):
                self.sequence_status = values["status"]
            elif "SET status = 'completed'" in sql:
                self.sequence_status = "completed"
            return Result()
        if "INSERT INTO public.lead_messages" in sql:
            return Result()
        if "INSERT INTO public.whatsapp_customer_followup_stages" in sql:
            return Result()
        raise AssertionError(sql)


class FollowupEngine:
    def __init__(self, connection):
        self.connection = connection

    def begin(self):
        return self.connection


class APIResponse:
    def __init__(self, *, ok=True, body=None, status_code=None):
        self.ok = ok
        self.status_code = status_code if status_code is not None else (
            200 if ok else 400
        )
        self.body = (
            (
                {"messages": [{"id": "wamid.followup-1"}]}
                if ok else {"error": {"message": "rejected"}}
            )
            if body is None
            else body
        )

    def json(self):
        return self.body


def _fake_opt_out_classification(message):
    normalized = " ".join(
        message.casefold().strip().strip(" \t\r\n.!?,;:").split()
    )
    return normalized in {
        "stop",
        "unsubscribe",
        "cancel",
        "end",
        "quit",
        "please stop",
        "please stop contacting me",
        "please stop sending these",
        "i want you to stop texting me",
        "do not message me again",
        "don't message me",
        "i don't want any more messages",
        "please unsubscribe me",
        "i want to opt out",
        "please remove me from your contact list",
        "take me off your contact list",
        "don't stop contacting me",
    } and normalized != "don't stop contacting me"


def install_followup_connection(monkeypatch, **kwargs):
    connection = FollowupConnection(**kwargs)
    monkeypatch.setattr(
        followups, "engine", FollowupEngine(connection)
    )
    monkeypatch.setattr(
        followups,
        "_customer_followup_permission_is_verified",
        lambda _connection, _lead_id, _campaign_id: True,
    )
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "test-phone-id")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "test-access-token")
    return connection


def test_followup_config_defaults_and_fixed_templates(monkeypatch):
    for key in (
        "WHATSAPP_CUSTOMER_FOLLOWUP_FIRST_DELAY_MINUTES",
        "WHATSAPP_CUSTOMER_FOLLOWUP_SECOND_DELAY_MINUTES",
        "WHATSAPP_CUSTOMER_FOLLOWUP_POLL_SECONDS",
        "WHATSAPP_CUSTOMER_FOLLOWUP_FIRST_TEMPLATE",
        "WHATSAPP_CUSTOMER_FOLLOWUP_SECOND_TEMPLATE",
    ):
        monkeypatch.delenv(key, raising=False)

    first, second, polling, first_text, second_text = (
        whatsapp_customer_followup_settings()
    )

    assert (first, second, polling) == (5, 10, 5)
    assert first_text == (
        "Hi, just checking in to see if you had a chance to review my last "
        "message. Is there anything I can clarify?"
    )
    assert second_text == (
        "Hi, I wanted to follow up once more. If you’re still interested, "
        "reply here and I’ll be happy to help."
    )


def approved_template_definition(
    *,
    stage=1,
    approved=True,
    components=None,
):
    return {
        str(stage): {
            "name": "unit_test_approved_template",
            "language": "en_US",
            "approval_reference": "unit-test/evidence-1",
            "approved": approved,
            "components": (
                [{"type": "body", "parameters": [
                    {"source": "followup_message"},
                    {"source": "customer_first_name"},
                ]}]
                if components is None else components
            ),
        }
    }


def test_approved_template_configuration_requires_explicit_attestation(
    monkeypatch,
):
    monkeypatch.delenv(
        "WHATSAPP_CUSTOMER_FOLLOWUP_APPROVED_TEMPLATES_JSON",
        raising=False,
    )
    assert whatsapp_customer_followup_approved_template(1) is None

    monkeypatch.setenv(
        "WHATSAPP_CUSTOMER_FOLLOWUP_APPROVED_TEMPLATES_JSON",
        json.dumps(approved_template_definition(approved=False)),
    )
    with pytest.raises(RuntimeError, match="approval reference"):
        whatsapp_customer_followup_approved_template(1)


@pytest.mark.parametrize(
    "raw",
    [
        "{not json",
        json.dumps({"1": {"name": "not-a-complete-approval"}}),
        json.dumps({
            "1": {
                **approved_template_definition()["1"],
                "components": [{
                    "type": "body",
                    "parameters": [{"source": "arbitrary_customer_data"}],
                }],
            }
        }),
    ],
)
def test_approved_template_configuration_fails_closed(monkeypatch, raw):
    monkeypatch.setenv(
        "WHATSAPP_CUSTOMER_FOLLOWUP_APPROVED_TEMPLATES_JSON",
        raw,
    )

    with pytest.raises(RuntimeError):
        whatsapp_customer_followup_approved_template(1)


def test_service_window_uses_free_form_text(monkeypatch):
    connection = install_followup_connection(monkeypatch)
    monkeypatch.delenv(
        "WHATSAPP_CUSTOMER_FOLLOWUP_APPROVED_TEMPLATES_JSON",
        raising=False,
    )
    requests_sent = []
    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda _url, **kwargs: (
            requests_sent.append(kwargs["json"]) or APIResponse()
        ),
    )

    outcome = followups._send_claimed_stage(CLAIM)

    assert outcome == "sent"
    assert requests_sent[0]["type"] == "text"
    assert "template" not in requests_sent[0]
    assert not any(
        "SET template_name" in sql
        for sql, _values in connection.statements
    )


def test_expired_service_window_uses_configured_approved_template(
    monkeypatch,
):
    connection = install_followup_connection(monkeypatch, service_window=False)
    monkeypatch.setenv(
        "WHATSAPP_CUSTOMER_FOLLOWUP_APPROVED_TEMPLATES_JSON",
        json.dumps(approved_template_definition()),
    )
    requests_sent = []
    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda _url, **kwargs: (
            requests_sent.append(kwargs["json"]) or APIResponse()
        ),
    )

    outcome = followups._send_claimed_stage(CLAIM)

    assert outcome == "sent"
    assert requests_sent[0]["type"] == "template"
    assert requests_sent[0]["template"] == {
        "name": "unit_test_approved_template",
        "language": {"code": "en_US"},
        "components": [{
            "type": "body",
            "parameters": [
                {
                    "type": "text",
                    "text": (
                        "Hi, just checking in to see if you had a chance to "
                        "review my last message. Is there anything I can "
                        "clarify?"
                    ),
                },
                {"type": "text", "text": "Synthetic"},
            ],
        }],
    }
    assert any(
        values.get("template_name") == "unit_test_approved_template"
        and values.get("template_language") == "en_US"
        and values.get("template_approval_reference")
            == "unit-test/evidence-1"
        for sql, values in connection.statements
        if "SET template_name" in sql
    )
    assert any(
        "unit_test_approved_template (en_US)" in values.get("message", "")
        for sql, values in connection.statements
        if "INSERT INTO public.lead_messages" in sql
    )


def test_second_followup_uses_its_own_approved_template(monkeypatch):
    connection = install_followup_connection(
        monkeypatch,
        service_window=False,
        stage=2,
    )
    second_claim = {**CLAIM, "stage": 2}
    monkeypatch.setenv(
        "WHATSAPP_CUSTOMER_FOLLOWUP_APPROVED_TEMPLATES_JSON",
        json.dumps(approved_template_definition(stage=2)),
    )
    requests_sent = []
    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda _url, **kwargs: (
            requests_sent.append(kwargs["json"]) or APIResponse()
        ),
    )

    outcome = followups._send_claimed_stage(second_claim)

    assert outcome == "sent"
    assert requests_sent[0]["type"] == "template"
    assert requests_sent[0]["template"]["name"] == (
        "unit_test_approved_template"
    )
    assert any(
        values.get("template_name") == "unit_test_approved_template"
        for sql, values in connection.statements
        if "SET template_name" in sql
    )


@pytest.mark.parametrize(
    ("configuration", "reason"),
    [
        (None, "approved_whatsapp_template_not_configured"),
        ("invalid-json", "whatsapp_template_configuration_invalid"),
    ],
)
def test_expired_service_window_fails_closed_without_valid_template(
    monkeypatch,
    configuration,
    reason,
):
    connection = install_followup_connection(monkeypatch, service_window=False)
    if configuration is None:
        monkeypatch.delenv(
            "WHATSAPP_CUSTOMER_FOLLOWUP_APPROVED_TEMPLATES_JSON",
            raising=False,
        )
    else:
        monkeypatch.setenv(
            "WHATSAPP_CUSTOMER_FOLLOWUP_APPROVED_TEMPLATES_JSON",
            configuration,
        )
    requests_sent = []
    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda *_args, **_kwargs: requests_sent.append(1),
    )

    outcome = followups._send_claimed_stage(CLAIM)

    assert outcome == "skipped"
    assert requests_sent == []
    assert any(
        values.get("reason") == reason
        for sql, values in connection.statements
        if "UPDATE public.whatsapp_customer_followup_stages" in sql
    )


@pytest.mark.parametrize(
    ("response", "outcome"),
    [
        (
            APIResponse(
                ok=False,
                body={"error": {"message": "definite rejection"}},
                status_code=400,
            ),
            "failed",
        ),
        (
            APIResponse(
                ok=False,
                body={"error": {"message": "server error"}},
                status_code=500,
            ),
            "unknown",
        ),
    ],
)
def test_template_send_rejection_and_uncertain_outcomes_are_terminal(
    monkeypatch,
    response,
    outcome,
):
    connection = install_followup_connection(monkeypatch, service_window=False)
    monkeypatch.setenv(
        "WHATSAPP_CUSTOMER_FOLLOWUP_APPROVED_TEMPLATES_JSON",
        json.dumps(approved_template_definition()),
    )
    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda *_args, **_kwargs: response,
    )

    assert followups._send_claimed_stage(CLAIM) == outcome
    assert connection.stage_status == outcome
    assert connection.sequence_status == "completed"
    assert not any(
        "SET status = 'pending'" in sql
        for sql, _values in connection.statements
    )


@pytest.mark.parametrize(
    "key",
    [
        "WHATSAPP_CUSTOMER_FOLLOWUP_POLL_SECONDS",
    ],
)
def test_followup_timing_config_rejects_non_positive_values(monkeypatch, key):
    monkeypatch.setenv(key, "0")
    with pytest.raises(RuntimeError, match="positive integer"):
        whatsapp_customer_followup_settings()


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("WHATSAPP_CUSTOMER_FOLLOWUP_FIRST_DELAY_MINUTES", "6"),
        ("WHATSAPP_CUSTOMER_FOLLOWUP_SECOND_DELAY_MINUTES", "9"),
    ],
)
def test_followup_delay_config_cannot_change_required_intervals(
    monkeypatch, key, value
):
    monkeypatch.setenv(key, value)
    with pytest.raises(RuntimeError, match="fixed at 5 and 10"):
        whatsapp_customer_followup_settings()


def test_stale_claim_recovery_marks_unknown_and_never_requeues(monkeypatch):
    class RecoveryResult:
        rowcount = 2

        @staticmethod
        def scalar_one():
            return 2

    class RecoveryConnection:
        def __init__(self):
            self.statement = None

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, statement, params):
            self.statement = str(statement)
            self.params = params
            return RecoveryResult()

    class RecoveryEngine:
        def __init__(self):
            self.connection = RecoveryConnection()

        def begin(self):
            return self.connection

    engine = RecoveryEngine()
    monkeypatch.setattr(followups, "engine", engine)

    assert followups._recover_stale_claims() == 2
    sql = engine.connection.statement
    assert "status = 'unknown'" in sql
    assert "stale_claim_outcome_unknown" in sql
    assert "attempted_at <= CURRENT_TIMESTAMP" in sql
    assert "status = 'pending'" in sql
    assert "SET status = 'pending'" not in sql
    assert engine.connection.params == {
        "stale_minutes": followups.STALE_CLAIM_MINUTES
    }


def test_late_confirmed_outcome_resolves_unknown_stage_once(monkeypatch):
    connection = install_followup_connection(monkeypatch)
    connection.sequence_status = "completed"
    connection.stage_status = "unknown"
    prepared = {
        "sequence_id": CLAIM["sequence_id"],
        "stage_id": CLAIM["stage_id"],
        "lead_id": CLAIM["lead_id"],
        "stage_number": 1,
        "sales_person_id": CLAIM["sales_person_id"],
        "second_delay_minutes": 10,
        "message": "Existing Follow-up 1 template",
    }

    followups._record_send_outcome(
        prepared,
        "sent",
        provider_message_id="wamid.late-confirmed",
    )
    first_history_insert_count = sum(
        "INSERT INTO public.lead_messages" in sql
        for sql, _values in connection.statements
    )
    followups._record_send_outcome(
        prepared,
        "sent",
        provider_message_id="wamid.late-confirmed",
    )

    assert connection.sequence_status == "completed"
    assert connection.stage_status == "sent"
    assert connection.stage_provider_message_id == "wamid.late-confirmed"
    assert connection.stage_accepted_at is not None
    assert sum(
        "INSERT INTO public.lead_messages" in sql
        for sql, _values in connection.statements
    ) == first_history_insert_count == 1
    assert not any(
        "SET status = 'active'" in sql
        or "INSERT INTO public.whatsapp_customer_followup_stages" in sql
        for sql, _values in connection.statements
    )


def test_unknown_outcome_is_not_recorded_as_confirmed_or_retried(monkeypatch):
    connection = install_followup_connection(monkeypatch)

    followups._record_send_outcome(
        {
            "sequence_id": CLAIM["sequence_id"],
            "stage_id": CLAIM["stage_id"],
            "lead_id": CLAIM["lead_id"],
            "stage_number": 1,
            "sales_person_id": CLAIM["sales_person_id"],
            "second_delay_minutes": 10,
            "message": "Existing Follow-up 1 template",
        },
        "unknown",
        reason="whatsapp_api_outcome_unknown",
    )

    assert connection.stage_status == "unknown"
    assert connection.stage_provider_message_id is None
    assert connection.stage_accepted_at is None
    assert connection.sequence_status == "completed"
    assert not any(
        "INSERT INTO public.lead_messages" in sql
        for sql, _values in connection.statements
    )


def test_database_readiness_check_does_not_claim_or_send(monkeypatch):
    class MappingResult:
        @staticmethod
        def one():
            return {
                "current_role": "crm_followup_worker",
                "worker_role_restricted": True,
                "consent_runtime_membership": True,
                "consent_owner_restricted": True,
                "alembic_revision": "20261107_31",
                "public_schema_usage": True,
                "public_schema_create": False,
                "relations_exist": True,
                "required_selects": True,
                "required_updates": True,
                "lead_message_insert": True,
                "consent_ownership": True,
                "no_public_table_privileges": True,
                "classifier_security": True,
                "consent_crypto_security": True,
                "pgcrypto_security": True,
                "classifier_execute": True,
            }

    class ReadinessConnection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        @staticmethod
        def execute(statement, _params=None):
            sql = str(statement)
            if "LIMIT 0" in sql:
                assert "whatsapp_customer_followup_sequences" in sql
                assert "whatsapp_consent_global_opt_outs" in sql
                return object()
            assert "alembic_revision" in sql
            class ResultProxy:
                @staticmethod
                def mappings():
                    return MappingResult()

            return ResultProxy()

    class ReadinessEngine:
        @staticmethod
        def connect():
            return ReadinessConnection()

    monkeypatch.setattr(followups, "engine", ReadinessEngine())
    monkeypatch.setenv("WHATSAPP_FOLLOWUP_DB_ROLE", "crm_followup_worker")

    assert followups.check_database_readiness() is True


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("current_role", "crm_api"),
        ("worker_role_restricted", False),
        ("consent_runtime_membership", False),
        ("consent_owner_restricted", False),
        ("alembic_revision", "20261107_30"),
        ("public_schema_create", True),
        ("required_selects", False),
        ("required_updates", False),
        ("consent_ownership", False),
        ("no_public_table_privileges", False),
        ("classifier_security", False),
        ("consent_crypto_security", False),
        ("pgcrypto_security", False),
        ("classifier_execute", False),
    ],
)
def test_database_readiness_fails_closed_for_role_schema_and_acl(
    monkeypatch, field, value
):
    readiness = {
        "current_role": "crm_followup_worker",
        "worker_role_restricted": True,
        "consent_runtime_membership": True,
        "consent_owner_restricted": True,
        "alembic_revision": "20261107_31",
        "public_schema_usage": True,
        "public_schema_create": False,
        "relations_exist": True,
        "required_selects": True,
        "required_updates": True,
        "lead_message_insert": True,
        "consent_ownership": True,
        "no_public_table_privileges": True,
        "classifier_security": True,
        "consent_crypto_security": True,
        "pgcrypto_security": True,
        "classifier_execute": True,
    }
    readiness[field] = value

    class MappingResult:
        @staticmethod
        def one():
            return readiness

    class ReadinessConnection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        @staticmethod
        def execute(_statement, _params=None):
            class ResultProxy:
                @staticmethod
                def mappings():
                    return MappingResult()

            return ResultProxy()

    class ReadinessEngine:
        @staticmethod
        def connect():
            return ReadinessConnection()

    monkeypatch.setattr(followups, "engine", ReadinessEngine())
    monkeypatch.setenv("WHATSAPP_FOLLOWUP_DB_ROLE", "crm_followup_worker")

    assert followups.check_database_readiness() is False


def test_database_readiness_requires_explicit_worker_role(monkeypatch):
    monkeypatch.delenv("WHATSAPP_FOLLOWUP_DB_ROLE", raising=False)

    class ReadinessEngine:
        @staticmethod
        def connect():
            raise AssertionError("database must not be queried without role")

    monkeypatch.setattr(followups, "engine", ReadinessEngine())

    assert followups.check_database_readiness() is False


def test_worker_heartbeat_is_atomic_and_contains_only_process_metadata(
    monkeypatch, tmp_path
):
    heartbeat_path = tmp_path / "worker-health.json"
    monkeypatch.setenv(
        "WHATSAPP_CUSTOMER_FOLLOWUP_HEARTBEAT_FILE",
        str(heartbeat_path),
    )

    followups.write_worker_heartbeat()

    heartbeat = json.loads(heartbeat_path.read_text(encoding="utf-8"))
    assert heartbeat["process_id"] == followups.os.getpid()
    assert datetime.fromisoformat(heartbeat["heartbeat_at"]).tzinfo
    assert list(tmp_path.iterdir()) == [heartbeat_path]


def test_worker_process_health_requires_fresh_live_heartbeat(
    monkeypatch, tmp_path
):
    heartbeat_path = tmp_path / "worker-health.json"
    monkeypatch.setenv(
        "WHATSAPP_CUSTOMER_FOLLOWUP_HEARTBEAT_FILE",
        str(heartbeat_path),
    )
    monkeypatch.setenv(
        "WHATSAPP_CUSTOMER_FOLLOWUP_POLL_SECONDS",
        "5",
    )
    heartbeat_path.write_text(
        json.dumps({
            "process_id": followups.os.getpid(),
            "heartbeat_at": datetime.now(timezone.utc).isoformat(),
        }),
        encoding="utf-8",
    )
    assert followups.check_worker_process_health() is True

    heartbeat_path.write_text(
        json.dumps({
            "process_id": followups.os.getpid(),
            "heartbeat_at": (
                datetime.now(timezone.utc) - timedelta(minutes=10)
            ).isoformat(),
        }),
        encoding="utf-8",
    )
    assert followups.check_worker_process_health() is False


def test_worker_process_health_fails_closed_without_heartbeat(
    monkeypatch, tmp_path
):
    monkeypatch.setenv(
        "WHATSAPP_CUSTOMER_FOLLOWUP_HEARTBEAT_FILE",
        str(tmp_path / "missing-health.json"),
    )

    assert followups.check_worker_process_health() is False


def test_operational_alert_posts_only_allowlisted_details(monkeypatch):
    sent = {}

    class AlertResponse:
        @staticmethod
        def raise_for_status():
            return None

    def fake_post(url, **kwargs):
        sent["url"] = url
        sent.update(kwargs)
        return AlertResponse()

    monkeypatch.setenv(
        "WHATSAPP_CUSTOMER_FOLLOWUP_ALERT_WEBHOOK_URL",
        "https://alerts.example.invalid/ingest",
    )
    monkeypatch.setattr(followups.requests, "post", fake_post)

    assert followups.emit_operational_alert(
        "meta_outcomes_unresolved",
        count=2,
        customer_phone="+15551234567",
        access_token="synthetic-secret",
    ) is True
    assert sent["json"]["event"] == "meta_outcomes_unresolved"
    assert sent["json"]["details"] == {"count": 2}
    assert "+15551234567" not in str(sent["json"])
    assert "synthetic-secret" not in str(sent["json"])


@pytest.mark.parametrize(
    "url",
    [
        "http://alerts.example.invalid/ingest",
        "https://user:password@alerts.example.invalid/ingest",
    ],
)
def test_operational_alert_rejects_non_https_and_secret_url(
    monkeypatch, url
):
    monkeypatch.setenv(
        "WHATSAPP_CUSTOMER_FOLLOWUP_ALERT_WEBHOOK_URL",
        url,
    )
    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda *_args, **_kwargs: pytest.fail(
            "invalid alert endpoint must not receive a request"
        ),
    )
    assert followups.emit_operational_alert(
        "worker_process_exited"
    ) is False


def test_operational_alert_rejects_query_string_credentials(monkeypatch):
    monkeypatch.setenv(
        "WHATSAPP_CUSTOMER_FOLLOWUP_ALERT_WEBHOOK_URL",
        "https://alerts.example.invalid/ingest?token=synthetic-secret",
    )
    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda *_args, **_kwargs: pytest.fail(
            "an alert URL with query credentials must not receive a request"
        ),
    )

    assert followups.emit_operational_alert(
        "worker_process_exited"
    ) is False


def test_worker_logging_uses_configured_rotating_file(tmp_path, monkeypatch):
    log_path = tmp_path / "logs" / "whatsapp-followups.log"
    captured = {}
    monkeypatch.setenv(
        "WHATSAPP_CUSTOMER_FOLLOWUP_LOG_FILE",
        str(log_path),
    )
    monkeypatch.setattr(
        followups.logging,
        "basicConfig",
        lambda **kwargs: captured.update(kwargs),
    )

    followups.configure_worker_logging()

    file_handler = next(
        handler for handler in captured["handlers"]
        if isinstance(handler, followups.RotatingFileHandler)
    )
    assert file_handler.baseFilename == str(log_path)
    assert file_handler.maxBytes == 5 * 1024 * 1024
    assert file_handler.backupCount == 10
    assert log_path.parent.is_dir()
    file_handler.close()


def test_worker_recovers_after_a_failed_job_cycle(monkeypatch):
    job_calls = []
    sleep_calls = []

    def run_job():
        job_calls.append(True)
        if len(job_calls) == 1:
            raise RuntimeError("synthetic database failure")
        return {
            "due_leads_checked": 0,
            "messages_sent": 0,
            "skipped_or_cancelled": 0,
            "failed_or_unknown": 0,
            "stale_claims_recovered": 0,
            "stale_manual_attempts_recovered": 0,
        }

    def sleep(_seconds):
        sleep_calls.append(True)
        if len(sleep_calls) == 2:
            raise KeyboardInterrupt

    monkeypatch.setattr(sys, "argv", ["worker"])
    monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", "true")
    monkeypatch.setattr(followups, "check_database_readiness", lambda: True)
    monkeypatch.setattr(followups, "run_whatsapp_customer_followups_job", run_job)
    monkeypatch.setattr(followups.time, "sleep", sleep)

    with pytest.raises(KeyboardInterrupt):
        followups.main()

    assert len(job_calls) == 2


def test_worker_stays_idle_when_followup_flag_is_disabled(monkeypatch):
    class UnexpectedEngine:
        def begin(self):
            raise AssertionError("disabled worker must not query or claim")

        def connect(self):
            raise AssertionError("disabled worker must not query due stages")

    monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", "false")
    monkeypatch.setattr(followups, "engine", UnexpectedEngine())

    assert followups.run_whatsapp_customer_followups_job() == {
        "due_leads_checked": 0,
        "messages_sent": 0,
        "skipped_or_cancelled": 0,
        "failed_or_unknown": 0,
        "stale_claims_recovered": 0,
        "stale_manual_attempts_recovered": 0,
    }


def test_due_stage_claim_is_persistent_and_concurrency_safe(monkeypatch):
    store = ClaimStore()
    monkeypatch.setattr(followups, "engine", ClaimEngine(store))

    with ThreadPoolExecutor(max_workers=8) as executor:
        claims = list(executor.map(
            lambda _index: followups._claim_due_stage(83),
            range(8),
        ))

    assert sum(claim is not None for claim in claims) == 1
    assert store.stage_status == "processing"


def test_customer_reply_before_claim_prevents_claim(monkeypatch):
    store = ClaimStore(stage_status="cancelled")
    monkeypatch.setattr(followups, "engine", ClaimEngine(store))

    assert followups._claim_due_stage(83) is None


def test_unknown_time_inbound_cancels_both_stages_before_send(monkeypatch):
    connection = install_followup_connection(monkeypatch)
    connection.unknown_event_since_sequence = True
    connection.has_unknown_event = True
    requests_sent = []
    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda *_args, **_kwargs: requests_sent.append(1),
    )

    outcome = followups._send_claimed_stage(CLAIM)

    assert outcome == "cancelled"
    assert requests_sent == []
    assert connection.sequence_status == "cancelled"
    assert connection.stage_status == "cancelled"
    assert any(
        values.get("reason") == "unknown_inbound_event_time"
        for sql, values in connection.statements
        if "UPDATE public.whatsapp_customer_followup_stages" in sql
    )


def test_second_stage_waits_until_first_stage_is_accepted(monkeypatch):
    store = ClaimStore(
        stage=2,
        first_stage_status="processing",
    )
    monkeypatch.setattr(followups, "engine", ClaimEngine(store))

    assert followups._claim_due_stage(83) is None
    assert store.stage_status == "pending"

    store.first_stage_status = "sent"
    claim = followups._claim_due_stage(83)

    assert claim is not None
    assert claim["stage"] == 2
    assert store.stage_status == "processing"


@pytest.mark.parametrize("first_stage_status", ["failed", "unknown"])
def test_second_stage_is_not_claimed_after_failed_or_uncertain_first_send(
    monkeypatch, first_stage_status
):
    store = ClaimStore(
        stage=2,
        first_stage_status=first_stage_status,
    )
    monkeypatch.setattr(followups, "engine", ClaimEngine(store))

    assert followups._claim_due_stage(83) is None
    assert store.stage_status == "pending"


@pytest.mark.parametrize(
    "body",
    [
        {"messages": [{"id": ""}]},
        {"messages": [{"id": "   "}]},
        {"messages": [{"id": "not a provider id"}]},
        {"messages": [{"id": "x" * 513}]},
        {"messages": [{"id": None}]},
        {"messages": [{"id": 123}]},
        {
            "messages": [
                {"id": "wamid.first"},
                {"id": "wamid.second"},
            ]
        },
    ],
)
def test_worker_treats_unusable_provider_ids_as_uncertain(monkeypatch, body):
    connection = install_followup_connection(monkeypatch)
    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda *_args, **_kwargs: APIResponse(body=body),
    )

    outcome = followups._send_claimed_stage(CLAIM)

    assert outcome == "unknown"
    assert connection.stage_status == "unknown"
    assert any(
        values.get("status") == "unknown"
        for sql, values in connection.statements
        if "whatsapp_customer_followup_stages" in sql
    )
    assert not any(
        "SET status = 'sent'" in sql
        for sql, _values in connection.statements
    )


def test_followup_skips_when_permission_is_missing_or_unknown(monkeypatch):
    connection = install_followup_connection(monkeypatch)
    monkeypatch.setattr(
        followups,
        "_customer_followup_permission_is_verified",
        lambda _connection, _lead_id, _campaign_id: False,
    )
    requests_sent = []
    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda *_args, **_kwargs: requests_sent.append(1),
    )

    outcome = followups._send_claimed_stage(CLAIM)

    assert outcome == "skipped"
    assert requests_sent == []
    assert any(
        values.get("reason") == "whatsapp_permission_unverified"
        for sql, values in connection.statements
        if "UPDATE public.whatsapp_customer_followup_stages" in sql
    )
    assert any(
        values.get("status") == "cancelled"
        for sql, values in connection.statements
        if "UPDATE public.whatsapp_customer_followup_sequences" in sql
    )


def test_verified_permission_allows_followup_eligibility_checks(monkeypatch):
    connection = install_followup_connection(monkeypatch)
    permission_checks = []

    def verified(connection_arg, lead_id, campaign_id):
        permission_checks.append((connection_arg, lead_id, campaign_id))
        return True

    monkeypatch.setattr(
        followups,
        "_customer_followup_permission_is_verified",
        verified,
    )
    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda *_args, **_kwargs: APIResponse(),
    )

    outcome = followups._send_claimed_stage(CLAIM)

    assert outcome == "sent"
    assert permission_checks == [(connection, 83, 77)]


def test_accepted_first_followup_starts_second_stage_delay(monkeypatch):
    connection = install_followup_connection(monkeypatch)
    first_accepted_at = NOW

    class FrozenDateTime:
        @staticmethod
        def now(tz=None):
            assert tz is timezone.utc
            return first_accepted_at

    monkeypatch.setattr(followups, "datetime", FrozenDateTime)
    sent = []
    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda url, **kwargs: (
            sent.append((url, kwargs)) or APIResponse()
        ),
    )

    outcome = followups._send_claimed_stage(CLAIM)

    assert outcome == "sent"
    assert sent[0][1]["json"]["text"]["body"] == (
        whatsapp_customer_followup_settings()[3]
    )
    assert not any(
        "INSERT INTO public.whatsapp_customer_followup_stages" in sql
        for sql, _params in connection.statements
    )
    assert any(
        "provider_message_id" in sql
        and values.get("provider_message_id") == "wamid.followup-1"
        for sql, values in connection.statements
    )
    message_insert = next(
        values for sql, values in connection.statements
        if "INSERT INTO public.lead_messages" in sql
    )
    assert message_insert["message"].startswith(
        followups.OUTGOING_MESSAGE_MARKER
    )
    stage_two_reschedule = next(
        (sql, values) for sql, values in connection.statements
        if "SET due_at = :accepted_at" in sql
    )
    assert "AND stage = 2" in stage_two_reschedule[0]
    assert "AND status = 'pending'" in stage_two_reschedule[0]
    assert stage_two_reschedule[1] == {
        "accepted_at": first_accepted_at,
        "delay_minutes": 10,
        "sequence_id": CLAIM["sequence_id"],
    }


def test_accepted_second_followup_completes_sequence(monkeypatch):
    connection = install_followup_connection(monkeypatch, stage=2)
    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda *_args, **_kwargs: APIResponse(
            body={"messages": [{"id": "wamid.followup-2"}]}
        ),
    )

    outcome = followups._send_claimed_stage({**CLAIM, "stage": 2})

    assert outcome == "sent"
    assert any(
        "SET status = 'completed'" in sql
        for sql, _values in connection.statements
    )
    assert not any(
        "INSERT INTO public.whatsapp_customer_followup_stages" in sql
        for sql, _values in connection.statements
    )


def test_stage_two_is_cancelled_for_reply_after_first_followup(monkeypatch):
    connection = install_followup_connection(
        monkeypatch,
        stage=2,
        inbound=NOW - timedelta(minutes=1),
    )
    requests_sent = []
    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda *_args, **_kwargs: requests_sent.append(1),
    )

    outcome = followups._send_claimed_stage({**CLAIM, "stage": 2})

    assert outcome == "cancelled"
    assert requests_sent == []
    assert any(
        values.get("reason") == "customer_replied"
        for sql, values in connection.statements
        if "UPDATE public.whatsapp_customer_followup_stages" in sql
    )


def test_stage_two_cancels_for_reply_between_sequence_start_and_stage_one_acceptance(
    monkeypatch,
):
    sequence_started_at = NOW - timedelta(minutes=20)
    first_accepted_at = NOW - timedelta(minutes=10)
    reply_at = NOW - timedelta(minutes=15)
    connection = install_followup_connection(
        monkeypatch,
        stage=2,
        sequence_started_at=sequence_started_at,
        first_stage_accepted_at=first_accepted_at,
        inbound=reply_at,
        inbound_ingested_at=NOW - timedelta(minutes=1),
    )
    requests_sent = []
    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda *_args, **_kwargs: requests_sent.append(1),
    )

    outcome = followups._send_claimed_stage({**CLAIM, "stage": 2})

    assert outcome == "cancelled"
    assert requests_sent == []
    assert connection.sequence_status == "cancelled"
    assert connection.stage_status == "cancelled"


def test_stage_two_cancels_for_reply_after_stage_one_acceptance(monkeypatch):
    sequence_started_at = NOW - timedelta(minutes=20)
    first_accepted_at = NOW - timedelta(minutes=10)
    reply_at = NOW - timedelta(minutes=5)
    connection = install_followup_connection(
        monkeypatch,
        stage=2,
        sequence_started_at=sequence_started_at,
        first_stage_accepted_at=first_accepted_at,
        inbound=reply_at,
        inbound_ingested_at=NOW - timedelta(minutes=1),
    )
    requests_sent = []
    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda *_args, **_kwargs: requests_sent.append(1),
    )

    outcome = followups._send_claimed_stage({**CLAIM, "stage": 2})

    assert outcome == "cancelled"
    assert requests_sent == []
    assert connection.sequence_status == "cancelled"
    assert connection.stage_status == "cancelled"


def test_valid_old_reply_does_not_cancel_new_sequence(monkeypatch):
    sequence_started_at = NOW - timedelta(minutes=10)
    old_reply_at = sequence_started_at - timedelta(minutes=1)
    connection = install_followup_connection(
        monkeypatch,
        stage=2,
        sequence_started_at=sequence_started_at,
        first_stage_accepted_at=NOW - timedelta(minutes=3),
        inbound=old_reply_at,
        inbound_ingested_at=NOW - timedelta(minutes=1),
    )

    prepared = followups._prepare_claimed_stage({**CLAIM, "stage": 2})

    assert isinstance(prepared, dict)
    assert connection.sequence_status == "active"
    assert connection.stage_status == "processing"
    assert not any(
        values.get("reason") == "customer_replied"
        for sql, values in connection.statements
        if "UPDATE public.whatsapp_customer_followup_stages" in sql
    )


def test_late_delivery_uses_provider_time_not_ingestion_time(monkeypatch):
    sequence_started_at = NOW - timedelta(minutes=10)
    old_reply_at = sequence_started_at - timedelta(minutes=1)
    late_ingestion_at = NOW - timedelta(seconds=1)
    connection = install_followup_connection(
        monkeypatch,
        sequence_started_at=sequence_started_at,
        inbound=old_reply_at,
        inbound_ingested_at=late_ingestion_at,
    )

    prepared = followups._prepare_claimed_stage(CLAIM)

    assert isinstance(prepared, dict)
    query = next(
        sql for sql, _values in connection.statements
        if "MAX(message.provider_event_at)" in sql
    )
    assert "message.provider_event_at >= :sequence_started_at" not in query
    assert connection.inbound_query_values["sequence_started_at"] == (
        sequence_started_at
    )
    assert connection.inbound < connection.sequence_started_at
    assert connection.inbound_ingested_at > connection.sequence_started_at
    assert connection.sequence_status == "active"
    assert connection.stage_status == "processing"


def test_customer_reply_after_claim_but_before_pre_send_skips(
    monkeypatch,
):
    connection = install_followup_connection(monkeypatch)
    connection.customer_reply()
    requests_sent = []
    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda *_args, **_kwargs: requests_sent.append(1),
    )

    outcome = followups._send_claimed_stage(CLAIM)

    assert outcome == "cancelled"
    assert requests_sent == []


def test_worker_uses_valid_provider_event_times_from_verified_inbound_only(
    monkeypatch,
):
    connection = install_followup_connection(monkeypatch)
    monkeypatch.setattr(followups, "engine", FollowupEngine(connection))

    outcome = followups._prepare_claimed_stage(CLAIM)

    assert isinstance(outcome, dict)
    query = next(
        sql for sql, _values in connection.statements
        if "MAX(message.provider_event_at)" in sql
    )
    assert "message.direction = 'inbound'" in query
    assert "message.signature_verified IS TRUE" in query
    assert "message.ingested_at >= :sequence_started_at" in query


def test_replaced_sequence_after_claim_is_not_sent_before_pre_send(
    monkeypatch,
):
    connection = install_followup_connection(monkeypatch)
    connection.sequence_status = "cancelled"
    connection.stage_status = "cancelled"
    requests_sent = []
    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda *_args, **_kwargs: requests_sent.append(1),
    )

    outcome = followups._send_claimed_stage(CLAIM)

    assert outcome == "cancelled"
    assert requests_sent == []


def test_customer_reply_after_final_check_before_api_call_is_unavoidable(
    monkeypatch,
):
    connection = install_followup_connection(monkeypatch)
    original_prepare = followups._prepare_claimed_stage
    requests_sent = []

    def prepare_then_receive_reply(claim, settings=None):
        prepared = original_prepare(claim, settings)
        assert isinstance(prepared, dict)
        connection.customer_reply()
        return prepared

    def send(*_args, **_kwargs):
        assert connection.transaction_depth == 0
        requests_sent.append(1)
        return APIResponse()

    monkeypatch.setattr(
        followups, "_prepare_claimed_stage", prepare_then_receive_reply
    )
    monkeypatch.setattr(followups.requests, "post", send)

    outcome = followups._send_claimed_stage(CLAIM)

    assert outcome == "sent"
    assert requests_sent == [1]
    assert connection.sequence_status == "cancelled"
    assert connection.stage_status == "cancelled"
    assert not any(
        "INSERT INTO public.whatsapp_customer_followup_stages" in sql
        for sql, _values in connection.statements
    )


def test_customer_reply_during_send_cancels_second_stage_without_holding_db_lock(
    monkeypatch,
):
    connection = install_followup_connection(monkeypatch)
    requests_sent = []

    def send(*_args, **_kwargs):
        assert connection.transaction_depth == 0
        requests_sent.append(1)
        connection.customer_reply()
        return APIResponse()

    monkeypatch.setattr(followups.requests, "post", send)

    outcome = followups._send_claimed_stage(CLAIM)

    assert outcome == "sent"
    assert requests_sent == [1]
    assert connection.sequence_status == "cancelled"
    assert connection.stage_status == "cancelled"
    assert not any(
        "INSERT INTO public.whatsapp_customer_followup_stages" in sql
        for sql, _values in connection.statements
    )
    assert any(
        values.get("provider_message_id") == "wamid.followup-1"
        and "provider_message_id = :provider_message_id" in sql
        for sql, values in connection.statements
    )


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"assignment_user": 99}, "lead_assignment_ineligible"),
        ({"assignment_user": None}, "lead_assignment_ineligible"),
        ({"user_status": 0}, "lead_assignment_ineligible"),
        ({"user_type": 2}, "lead_assignment_ineligible"),
        (
            {
                "inbound_messages": [
                    {
                        "messages": "STOP",
                        "message_datetime": NOW - timedelta(minutes=10),
                    }
                ]
            },
            "customer_opted_out",
        ),
        (
            {
                "inbound": NOW - timedelta(hours=25),
                "service_window": False,
            },
            "whatsapp_template_configuration_invalid",
        ),
        (
            {"inbound": NOW - timedelta(minutes=1)},
            "customer_replied",
        ),
        (
            {"inbound": None},
            "no_customer_message",
        ),
    ],
)
def test_ineligible_followups_are_skipped_without_sending(
    monkeypatch, kwargs, reason, request
):
    if request.node.callspec.params["kwargs"].get("service_window") is False:
        monkeypatch.setenv(
            "WHATSAPP_CUSTOMER_FOLLOWUP_APPROVED_TEMPLATES_JSON",
            "invalid-json",
        )
    connection = install_followup_connection(monkeypatch, **kwargs)
    sent = []
    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda *_args, **_kwargs: sent.append(1),
    )

    outcome = followups._send_claimed_stage(CLAIM)

    assert outcome in {"skipped", "cancelled"}
    assert sent == []
    updates = [
        (sql, values) for sql, values in connection.statements
        if "UPDATE public.whatsapp_customer_followup_stages" in sql
    ]
    assert any(values.get("reason") == reason for _, values in updates)


@pytest.mark.parametrize(
    ("response", "raises", "expected_status"),
    [
        (APIResponse(ok=False, status_code=400), False, "'failed'"),
        (APIResponse(ok=False, status_code=500), False, "'unknown'"),
        (APIResponse(ok=False, status_code=408), False, "'unknown'"),
        (None, True, "'unknown'"),
        (APIResponse(body={"unexpected": True}), False, "'unknown'"),
    ],
)
def test_send_failures_are_not_retried_or_advanced(
    monkeypatch, response, raises, expected_status
):
    connection = install_followup_connection(monkeypatch)
    attempts = []

    def send(*_args, **_kwargs):
        attempts.append(1)
        if raises:
            raise followups.requests.Timeout("not logged")
        return response

    monkeypatch.setattr(followups.requests, "post", send)

    outcome = followups._send_claimed_stage(CLAIM)
    second_outcome = followups._send_claimed_stage(CLAIM)

    assert outcome == (
        "failed" if expected_status == "'failed'" else "unknown"
    )
    assert second_outcome == "not_sent"
    assert attempts == [1]
    assert not any(
        "INSERT INTO public.whatsapp_customer_followup_stages" in sql
        and values.get("delay_minutes") == 10
        for sql, values in connection.statements
    )
    expected_status_value = (
        "failed" if expected_status == "'failed'" else "unknown"
    )
    assert any(
        "SET status = :status" in sql
        and values.get("status") == expected_status_value
        for sql, values in connection.statements
    )
    assert any(
        "status = 'pending'" in sql and "SET status = 'cancelled'" in sql
        for sql, _values in connection.statements
    )
    assert not any(
        "SET due_at = :accepted_at" in sql
        for sql, _values in connection.statements
    )


def test_whatsapp_followup_migration_is_forward_only_without_consent_table():
    from importlib import import_module

    migration = import_module(
        "backend.alembic.versions."
        "20261027_18_whatsapp_customer_followups"
    )
    statements = []

    class Operations:
        def execute(self, statement):
            statements.append(str(statement))

    original_op = migration.op
    migration.op = Operations()
    try:
        migration.upgrade()
    finally:
        migration.op = original_op

    script = "\n".join(statements)
    assert migration.down_revision == "20261026_17"
    assert "whatsapp_customer_followup_preferences" not in script
    assert "consent_source" not in script
    assert "whatsapp_customer_followup_sequences" in script
    assert "UNIQUE (lead_id)" not in script
    assert "WHERE status = 'active'" in script
    assert "whatsapp_customer_followup_stages" in script
    assert "UNIQUE (sequence_id, stage)" in script
    assert "provider_message_id TEXT UNIQUE" in script
    assert "ADD COLUMN received_at TIMESTAMPTZ" in script
    assert "DROP TABLE" not in script

    with pytest.raises(RuntimeError, match="forward-only"):
        migration.downgrade()


def test_opt_out_classifier_migration_is_forward_only(monkeypatch):
    from importlib import import_module

    migration = import_module(
        "backend.alembic.versions."
        "20261031_22_whatsapp_opt_out_classifier"
    )
    statements = []

    class Operations:
        def execute(self, statement):
            statements.append(str(statement))

    monkeypatch.setattr(migration, "op", Operations())
    migration.upgrade()
    script = "\n".join(statements)

    assert migration.down_revision == "20261030_21"
    assert "is_whatsapp_opt_out_message" in script
    assert "record_verified_whatsapp_inbound" in script
    assert "opt_out_detected" in script
    assert "record_verified_whatsapp_inbound" in script
    assert "OWNER TO consent_owner" in script
    assert "TO consent_runtime" in script
    assert "DROP TABLE" not in script
    with pytest.raises(RuntimeError, match="forward-only"):
        migration.downgrade()


def test_followup_worker_uses_fixed_text_and_safe_api_headers(monkeypatch):
    connection = install_followup_connection(monkeypatch)
    requests_sent = []
    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda url, **kwargs: (
            requests_sent.append((url, kwargs)) or APIResponse()
        ),
    )

    followups._send_claimed_stage(CLAIM)

    assert len(requests_sent) == 1
    assert requests_sent[0][1]["json"]["type"] == "text"
    assert requests_sent[0][1]["headers"]["Authorization"].startswith("Bearer ")
    assert "access-token" in requests_sent[0][1]["headers"]["Authorization"]
    assert "customer" not in " ".join(
        values.get("message", "") for _, values in connection.statements
    ).casefold()


def test_assignment_reminder_settings_remain_independent(monkeypatch):
    from backend.config import assignment_reminder_intervals

    monkeypatch.setenv("ASSIGNMENT_CALL_REMINDER_MINUTES", "1440")
    monkeypatch.setenv("ASSIGNMENT_MESSAGE_REMINDER_MINUTES", "2880")
    monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_FIRST_DELAY_MINUTES", "5")
    monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_SECOND_DELAY_MINUTES", "10")

    assert assignment_reminder_intervals() == (1440, 2880)


def test_acceptance_migration_persists_provider_id_and_stale_claim_index():
    from importlib import import_module

    migration = import_module(
        "backend.alembic.versions."
        "20261029_20_whatsapp_followup_acceptance"
    )
    statements = []

    class Operations:
        def execute(self, statement):
            statements.append(str(statement))

    original_op = migration.op
    migration.op = Operations()
    try:
        migration.upgrade()
    finally:
        migration.op = original_op

    script = "\n".join(statements)
    assert migration.down_revision == "20261028_19"
    assert "provider_message_id TEXT" in script
    assert "accepted_at TIMESTAMPTZ" in script
    assert "ADD COLUMN trigger_received_at TIMESTAMPTZ" in script
    assert "UNIQUE (provider_message_id)" in script
    assert "ix_whatsapp_customer_followup_stage_stale_claim" in script
    assert "WHERE status = 'processing'" in script
    assert "DROP TABLE" not in script
    with pytest.raises(RuntimeError, match="forward-only"):
        migration.downgrade()


def test_migration_file_is_present_in_forward_alembic_chain():
    path = Path(
        "backend/alembic/versions/"
        "20261027_18_whatsapp_customer_followups.py"
    )
    assert path.is_file()


@pytest.mark.parametrize(
    ("messages", "expected"),
    [
        (["Hi there"], False),
        (["STOP"], True),
        (["STOP", "I still have a question"], True),
        (["stop.", "unsubscribe"], True),
        (["Please stop contacting me"], True),
        (["Please STOP sending these"], True),
        (["Do not message me again"], True),
        (["Please remove me from your contact list"], True),
        (["Can we cancel the meeting?"], False),
        (["Where is the unsubscribe setting?"], False),
        (["Don't stop contacting me"], False),
    ],
)
def test_recorded_opt_out_remains_in_force(
    monkeypatch, messages, expected
):
    rows = [
        {
            "messages": message,
            "message_datetime": NOW + timedelta(seconds=index),
        }
        for index, message in enumerate(messages)
    ]
    connection = install_followup_connection(
        monkeypatch, inbound_messages=rows
    )

    opted_out = followups._customer_has_opted_out(connection, 83, 77)

    assert opted_out is expected


def test_opt_out_remains_enforced_after_subsequent_customer_messages(
    monkeypatch,
):
    connection = install_followup_connection(
        monkeypatch,
        inbound_messages=[
            {
                "messages": "Please stop contacting me",
                "message_datetime": NOW - timedelta(minutes=10),
            },
            {
                "messages": "I have one more question",
                "message_datetime": NOW - timedelta(minutes=1),
            },
        ],
    )
    requests_sent = []
    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda *_args, **_kwargs: requests_sent.append(1),
    )

    outcome = followups._send_claimed_stage(CLAIM)

    assert outcome == "skipped"
    assert requests_sent == []
    assert any(
        values.get("reason") == "customer_opted_out"
        for sql, values in connection.statements
        if "UPDATE public.whatsapp_customer_followup_stages" in sql
    )


def test_new_campaign_grant_allows_messages_after_historical_opt_out(
    monkeypatch,
):
    stop_time = NOW - timedelta(minutes=10)
    connection = install_followup_connection(
        monkeypatch,
        inbound_messages=[{
            "messages": "Please stop contacting me",
            "message_datetime": stop_time,
        }],
        latest_grant_at=NOW - timedelta(minutes=5),
    )
    requests_sent = []
    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda *_args, **_kwargs: requests_sent.append(1) or APIResponse(),
    )

    outcome = followups._send_claimed_stage(CLAIM)

    assert outcome == "sent"
    assert requests_sent == [1]
    classifier_query = next(
        sql for sql, _values in connection.statements
        if "is_whatsapp_opt_out_message" in sql
    )
    assert "whatsapp_consent_events" in classifier_query
    assert "event.event_type = 'granted'" in classifier_query


def test_ordinary_inbound_can_follow_up_inside_service_window_without_phrase(
    monkeypatch,
):
    connection = install_followup_connection(
        monkeypatch,
        inbound_messages=[{
            "messages": "Hello, I am interested",
            "message_datetime": NOW - timedelta(hours=1),
        }],
    )
    requests_sent = []
    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda *_args, **_kwargs: (
            requests_sent.append(1) or APIResponse()
        ),
    )

    outcome = followups._send_claimed_stage(CLAIM)

    assert outcome == "sent"
    assert requests_sent == [1]
