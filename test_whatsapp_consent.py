from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

import backend.main as main
import backend.whatsapp_consent as consent
import backend.config as config
import backend.whatsapp_customer_followups as followups


NOW = datetime.now(timezone.utc)


class Result:
    def __init__(self, row=None, scalar=None):
        self.row = row
        self.scalar = scalar

    def mappings(self):
        return self

    def first(self):
        return self.row

    def scalar_one(self):
        return self.scalar


class ConsentConnection:
    def __init__(self, row):
        self.row = row
        self.executed = []

    def execute(self, statement, params=None):
        self.executed.append((str(statement), params or {}))
        return Result(self.row)


class ConsentEngine:
    def __init__(self, connection):
        self.connection = connection

    def begin(self):
        return self

    def connect(self):
        return self

    def __enter__(self):
        return self.connection

    def __exit__(self, *_args):
        return False


def permission_row(**overrides):
    row = {
        "campaign_status": "active",
        "starts_at": NOW - timedelta(days=1),
        "ends_at": None,
        "canonical_phone": "+14155552671",
        "event_type": "granted",
        "source_type": "customer_consent_form",
        "event_at": NOW - timedelta(hours=1),
        "phone_e164": "14155552671",
        "consent_text_hash": "a" * 64,
        "consent_text_version": "consent-v1",
        "global_opt_out_at": None,
    }
    row.update(overrides)
    return row


def test_feature_switch_defaults_to_disabled(monkeypatch):
    monkeypatch.delenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", raising=False)

    assert config.whatsapp_customer_followup_enabled() is False


def test_canonical_whatsapp_number_matches_database_digit_format():
    assert consent.canonical_whatsapp_number("+1 415 555 2671") == (
        "14155552671"
    )
    assert consent.canonical_whatsapp_number("١٥٥٥٠٠٠٠٠٠١") is None


def test_worker_skips_all_processing_when_disabled(monkeypatch):
    monkeypatch.delenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", raising=False)
    monkeypatch.setattr(
        followups,
        "_due_lead_ids",
        lambda: (_ for _ in ()).throw(AssertionError("should not scan")),
    )

    assert followups.run_whatsapp_customer_followups_job() == {
        "due_leads_checked": 0,
        "messages_sent": 0,
        "skipped_or_cancelled": 0,
        "failed_or_unknown": 0,
        "stale_claims_recovered": 0,
        "stale_manual_attempts_recovered": 0,
    }


def test_permission_requires_explicit_feature_enable(monkeypatch):
    connection = ConsentConnection(permission_row())
    monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", "false")

    permission = consent.check_customer_followup_permission(
        connection,
        lead_id=83,
        campaign_id=77,
    )

    assert permission.allowed is False
    assert permission.reason == "whatsapp_followups_disabled"
    assert connection.executed == []


def test_permission_accepts_matching_current_grant(monkeypatch):
    connection = ConsentConnection(permission_row())
    monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", "true")

    permission = consent.check_customer_followup_permission(
        connection,
        lead_id=83,
        campaign_id=77,
    )

    assert permission.allowed is True
    assert permission.reason == "consented"


def test_latest_revocation_and_missing_permission_fail_closed(monkeypatch):
    monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", "true")

    revoked = consent.check_customer_followup_permission(
        ConsentConnection(permission_row(event_type="revoked")),
        83,
        77,
    )
    missing = consent.check_customer_followup_permission(
        ConsentConnection(permission_row(event_type=None)),
        83,
        77,
    )

    assert revoked.allowed is False
    assert revoked.reason == "permission_not_granted"
    assert missing.allowed is False
    assert missing.reason == "permission_not_granted"


def test_new_customer_grant_after_staff_revocation_restores_campaign_permission(
    monkeypatch,
):
    monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", "true")
    connection = ConsentConnection(permission_row(
        event_type="granted",
        source_type="customer_consent_form",
        event_at=NOW - timedelta(minutes=5),
    ))

    permission = consent.check_customer_followup_permission(
        connection,
        83,
        77,
    )

    assert permission.allowed is True
    assert permission.reason == "consented"
    assert "ORDER BY event.event_at DESC, event.event_id DESC" in (
        connection.executed[0][0]
    )


@pytest.mark.parametrize(
    "field",
    [
        "business_display_name",
        "purpose",
        "message_types",
        "frequency_description",
        "withdrawal_instructions",
        "consent_text",
    ],
)
def test_consent_campaign_rejects_missing_disclosures(field):
    request_data = {
        "campaign_key": "test-campaign",
        "purpose": "customer follow-up",
        "business_display_name": "Unapproved test business",
        "consent_text_version": "draft-v1",
        "consent_text": "Draft consent copy pending review.",
        "message_types": "service follow-up messages",
        "frequency_description": "At most two messages.",
        "withdrawal_instructions": "Reply STOP to withdraw.",
    }
    request_data[field] = "   "

    with pytest.raises(ValueError, match="cannot be blank"):
        consent.CreateCampaignRequest(**request_data)


def test_staff_entered_evidence_never_grants_automated_permission(monkeypatch):
    monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", "true")
    connection = ConsentConnection(
        permission_row(source_type="staff_recorded_written_opt_in")
    )

    permission = consent.check_customer_followup_permission(
        connection,
        83,
        77,
    )

    assert permission.allowed is False
    assert permission.reason == "customer_consent_not_verified"
    assert "event.source_type" in connection.executed[0][0]


def test_global_opt_out_blocks_all_campaign_grants_until_new_grant(monkeypatch):
    monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", "true")
    blocked = consent.check_customer_followup_permission(
        ConsentConnection(
            permission_row(
                global_opt_out_at=NOW - timedelta(minutes=30),
                event_at=NOW - timedelta(hours=1),
            )
        ),
        83,
        77,
    )
    renewed = consent.check_customer_followup_permission(
        ConsentConnection(
            permission_row(
                global_opt_out_at=NOW - timedelta(minutes=30),
                event_at=NOW - timedelta(minutes=10),
            )
        ),
        83,
        77,
    )

    assert blocked.allowed is False
    assert blocked.reason == "customer_opted_out_globally"
    assert renewed.allowed is True


def test_wrong_phone_inactive_campaign_and_expired_campaign_fail_closed(monkeypatch):
    monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", "true")

    wrong_phone = consent.check_customer_followup_permission(
        ConsentConnection(permission_row(phone_e164="14155552672")),
        83,
        77,
    )
    inactive = consent.check_customer_followup_permission(
        ConsentConnection(permission_row(campaign_status="paused")),
        83,
        77,
    )
    expired = consent.check_customer_followup_permission(
        ConsentConnection(permission_row(ends_at=NOW - timedelta(seconds=1))),
        83,
        77,
    )

    assert wrong_phone.reason == "phone_mismatch"
    assert inactive.reason == "campaign_not_active"
    assert expired.reason == "campaign_closed"


def test_campaign_creation_is_draft_and_never_grants_permission(monkeypatch):
    captured = {}

    class CreateConnection:
        def execute(self, statement, params=None):
            sql = str(statement)
            if "SELECT campaign_id" in sql:
                return Result(row=None)
            if "create_whatsapp_consent_campaign" in sql:
                captured.update(params or {})
                return Result(scalar=77)
            if "set_whatsapp_consent_campaign_message_details" in sql:
                return Result(scalar=True)
            raise AssertionError(sql)

    monkeypatch.setattr(consent, "engine", ConsentEngine(CreateConnection()))
    app = TestClient(main.app)
    main.app.dependency_overrides[consent.admin_user] = lambda: {
        "user_id": 1,
        "user_type_id": 1,
        "status": 1,
    }

    response = app.post(
        "/whatsapp-consent/campaigns",
        json={
            "campaign_key": "test-campaign",
            "purpose": "One named test purpose",
            "business_display_name": "Fyntric Tech IT",
            "consent_text_version": "consent-v1",
            "consent_text": "I agree to exactly two test WhatsApp follow-ups.",
            "message_types": "Two campaign follow-ups",
            "frequency_description": "Two messages over one day",
            "withdrawal_instructions": "Reply STOP at any time",
        },
    )

    assert response.status_code == 201
    assert response.json()["status"] == "draft"
    assert consent.consent_text_hash(
        "consent-v1",
        "I agree to exactly two test WhatsApp follow-ups."
    ) == response.json()["consent_text_hash"]
    assert captured["consent_text"] == (
        "I agree to exactly two test WhatsApp follow-ups."
    )
    assert captured["created_by"] == 1


def test_campaign_creation_duplicate_constraint_returns_conflict(monkeypatch):
    class DuplicateConnection:
        def execute(self, statement, params=None):
            sql = str(statement)
            if "SELECT campaign_id" in sql:
                return Result(row=None)
            if "create_whatsapp_consent_campaign" in sql:
                raise IntegrityError(sql, params or {}, Exception("duplicate"))
            if "set_whatsapp_consent_campaign_message_details" in sql:
                return Result(scalar=True)
            raise AssertionError(sql)

    monkeypatch.setattr(consent, "engine", ConsentEngine(DuplicateConnection()))
    app = TestClient(main.app)

    response = app.post(
        "/whatsapp-consent/campaigns",
        json={
            "campaign_key": "test-campaign",
            "purpose": "One named test purpose",
            "business_display_name": "Fyntric Tech IT",
            "consent_text_version": "consent-v1",
            "consent_text": "I agree to exactly two test WhatsApp follow-ups.",
            "message_types": "Two campaign follow-ups",
            "frequency_description": "Two messages over one day",
            "withdrawal_instructions": "Reply STOP at any time",
        },
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "Campaign key already exists"


def test_staff_evidence_requires_safe_document_reference_and_hash():
    valid = consent.StaffEvidenceRequest(
        evidence_type="written_opt_in",
        lead_id=83,
        campaign_id=77,
        phone_e164="14155552671",
        document_reference="consent/records/record-42.pdf",
        document_hash="a" * 64,
    )
    assert valid.document_reference == "consent/records/record-42.pdf"

    with pytest.raises(ValueError):
        consent.StaffEvidenceRequest(
            evidence_type="written_opt_in",
            lead_id=83,
            campaign_id=77,
            phone_e164="14155552671",
            document_reference="https://unverified.example/document",
            document_hash="a" * 64,
        )


def test_customer_preview_uses_token_digest_and_no_store_headers(monkeypatch):
    token = "A" * 43
    preview_row = {
        "status": "issued",
        "expires_at": NOW + timedelta(hours=1),
        "phone_e164": "14155552671",
        "purpose": "Two campaign follow-ups",
        "business_display_name": "Fyntric Tech IT",
        "message_types": "Two follow-up messages",
        "frequency_description": "One after 5 minutes, one after 10 minutes",
        "withdrawal_instructions": "Reply STOP at any time",
        "consent_text": "I agree to this named campaign.",
        "consent_text_version": "v1",
        "decision": None,
    }

    class PreviewConnection:
        def __init__(self):
            self.params = None

        def execute(self, _statement, params=None):
            self.params = params
            return Result(row=preview_row)

    connection = PreviewConnection()
    monkeypatch.setattr(consent, "engine", ConsentEngine(connection))
    response = TestClient(main.app).post(
        "/whatsapp-consent/customer/preview",
        json={"token": token},
    )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["business_display_name"] == "Fyntric Tech IT"
    assert response.json()["phone_confirmation_hint"] == "ending in 2671"
    assert connection.params == {"token_digest": consent._token_digest(token)}
    assert token not in str(connection.params)


@pytest.mark.parametrize(
    ("preview_row", "expected_status"),
    [
        (None, 404),
        (
            {
                "status": "issued",
                "expires_at": NOW - timedelta(seconds=1),
                "decision": None,
            },
            410,
        ),
        (
            {
                "status": "accepted",
                "expires_at": NOW + timedelta(hours=1),
                "decision": "accepted",
            },
            409,
        ),
    ],
)
def test_customer_preview_rejects_invalid_expired_and_used_links(
    monkeypatch,
    preview_row,
    expected_status,
):
    class PreviewConnection:
        def execute(self, _statement, _params=None):
            return Result(row=preview_row)

    monkeypatch.setattr(
        consent,
        "engine",
        ConsentEngine(PreviewConnection()),
    )
    response = TestClient(main.app).post(
        "/whatsapp-consent/customer/preview",
        json={"token": "C" * 43},
    )

    assert response.status_code == expected_status
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["pragma"] == "no-cache"


def test_customer_decision_checks_canonical_phone_and_hashes_token(monkeypatch):
    token = "B" * 43

    class DecisionConnection:
        def __init__(self):
            self.calls = []

        def execute(self, statement, params=None):
            sql = str(statement)
            self.calls.append((sql, params or {}))
            if "SELECT phone_e164" in sql:
                return Result(row={"phone_e164": "14155552671"})
            if "decide_whatsapp_consent_request" in sql:
                return Result(scalar="accepted")
            raise AssertionError(sql)

    connection = DecisionConnection()
    monkeypatch.setattr(consent, "engine", ConsentEngine(connection))
    app = TestClient(main.app)
    accepted = app.post(
        "/whatsapp-consent/customer/decision",
        json={
            "token": token,
            "decision": "accepted",
            "phone_number": "+1 415 555 2671",
        },
    )
    mismatch = app.post(
        "/whatsapp-consent/customer/decision",
        json={
            "token": token,
            "decision": "accepted",
            "phone_number": "+1 (555) 000-0002",
        },
    )

    assert accepted.status_code == 200
    assert accepted.json() == {"decision": "accepted"}
    assert accepted.headers["cache-control"] == "no-store"
    assert mismatch.status_code == 422
    decision_calls = [
        params
        for sql, params in connection.calls
        if "decide_whatsapp_consent_request" in sql
    ]
    assert len(decision_calls) == 1
    assert decision_calls[0]["token_digest"] == consent._token_digest(token)
    assert token not in str(decision_calls)


@pytest.mark.parametrize(
    ("database_row", "decision_result", "expected_status"),
    [
        (None, None, 404),
        ({"phone_e164": "14155552671"}, "expired", 410),
    ],
)
def test_customer_decision_rejects_invalid_or_expired_link_without_caching(
    monkeypatch,
    database_row,
    decision_result,
    expected_status,
):
    class DecisionConnection:
        def execute(self, statement, _params=None):
            if "SELECT phone_e164" in str(statement):
                return Result(row=database_row)
            if "decide_whatsapp_consent_request" in str(statement):
                return Result(scalar=decision_result)
            raise AssertionError(str(statement))

    monkeypatch.setattr(
        consent,
        "engine",
        ConsentEngine(DecisionConnection()),
    )
    response = TestClient(main.app).post(
        "/whatsapp-consent/customer/decision",
        json={
            "token": "D" * 43,
            "decision": "accepted",
            "phone_number": "+1 415 555 2671",
        },
    )

    assert response.status_code == expected_status
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["pragma"] == "no-cache"


def test_consent_request_generates_hashed_token_and_manual_link(monkeypatch):
    captured = []
    user = {"user_id": 8, "user_type_id": 1, "status": 1}

    class RequestConnection:
        def execute(self, statement, params=None):
            sql = str(statement)
            captured.append((sql, params or {}))
            if "SELECT clock_timestamp()" in sql:
                return Result(scalar=NOW)
            if "SELECT canonical_phone FROM public.leads" in sql:
                return Result(row={"canonical_phone": "+14155552671"})
            if "create_whatsapp_consent_request" in sql:
                return Result(scalar=51)
            raise AssertionError(sql)

    monkeypatch.setattr(
        consent,
        "engine",
        ConsentEngine(RequestConnection()),
    )
    monkeypatch.setitem(
        main.app.dependency_overrides,
        consent.current_user,
        lambda: user,
    )
    response = TestClient(main.app).post(
        "/whatsapp-consent/campaigns/77/requests",
        json={"lead_id": 83},
    )

    assert response.status_code == 201
    body = response.json()
    token = body["consent_url"].split("#token=", 1)[1]
    request_params = next(
        params for sql, params in captured
        if "create_whatsapp_consent_request" in sql
    )
    assert body["delivery"] == "manual_only"
    assert len(token) >= 40
    assert request_params["token_digest"] == consent._token_digest(token)
    assert token not in str(request_params)
    assert request_params["phone_e164"] == "14155552671"


def test_assigned_salesperson_can_create_campaign_bound_manual_link(monkeypatch):
    user = {
        "user_id": 8,
        "user_type_id": consent.SALES_PERSON_USER_TYPE_ID,
        "status": 1,
    }
    calls = []

    class RequestConnection:
        def execute(self, statement, params=None):
            sql = str(statement)
            parameters = params or {}
            calls.append((sql, parameters))
            if "SELECT EXISTS" in sql:
                return Result(scalar=True)
            if "SELECT clock_timestamp()" in sql:
                return Result(scalar=NOW)
            if "SELECT canonical_phone FROM public.leads" in sql:
                return Result(row={"canonical_phone": "+14155552671"})
            if "create_whatsapp_consent_request" in sql:
                return Result(scalar=51)
            raise AssertionError(sql)

    monkeypatch.setattr(
        consent,
        "engine",
        ConsentEngine(RequestConnection()),
    )
    monkeypatch.setitem(
        main.app.dependency_overrides,
        consent.current_user,
        lambda: user,
    )

    response = TestClient(main.app).post(
        "/whatsapp-consent/campaigns/77/requests",
        json={"lead_id": 83},
    )

    assert response.status_code == 201
    body = response.json()
    request_params = next(
        params for sql, params in calls
        if "create_whatsapp_consent_request" in sql
    )
    assert body["delivery"] == "manual_only"
    assert body["consent_url"].startswith("http")
    assert request_params["lead_id"] == 83
    assert request_params["campaign_id"] == 77
    assert request_params["phone_e164"] == "14155552671"
    assert request_params["actor_user_id"] == 8
    assert request_params["expires_at"] == NOW + timedelta(hours=24)
    token = body["consent_url"].split("#token=", 1)[1]
    assert request_params["token_digest"] == consent._token_digest(token)
    assert token not in str(request_params)


def test_unassigned_salesperson_cannot_create_consent_link(monkeypatch):
    user = {
        "user_id": 8,
        "user_type_id": consent.SALES_PERSON_USER_TYPE_ID,
        "status": 1,
    }

    class RequestConnection:
        def __init__(self):
            self.calls = []

        def execute(self, statement, params=None):
            self.calls.append((str(statement), params or {}))
            return Result(scalar=False)

    connection = RequestConnection()
    monkeypatch.setattr(consent, "engine", ConsentEngine(connection))
    monkeypatch.setitem(
        main.app.dependency_overrides,
        consent.current_user,
        lambda: user,
    )

    response = TestClient(main.app).post(
        "/whatsapp-consent/campaigns/77/requests",
        json={"lead_id": 83},
    )

    assert response.status_code == 404
    assert len(connection.calls) == 1
    assert "create_whatsapp_consent_request" not in connection.calls[0][0]


def test_permission_lookup_is_scoped_to_requested_campaign(monkeypatch):
    monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", "true")
    connection = ConsentConnection(permission_row(event_type=None))

    result = consent.check_customer_followup_permission(
        connection,
        lead_id=83,
        campaign_id=78,
    )

    assert result.allowed is False
    assert result.reason == "permission_not_granted"
    assert connection.executed[0][1] == {
        "lead_id": 83,
        "campaign_id": 78,
    }


def test_consent_workflow_migration_is_forward_only(monkeypatch):
    from importlib import import_module

    migration = import_module(
        "backend.alembic.versions."
        "20261031_23_customer_whatsapp_consent_workflow"
    )
    statements = []

    class Operations:
        def execute(self, statement):
            statements.append(str(statement))

    monkeypatch.setattr(migration, "op", Operations())
    migration.upgrade()
    script = "\n".join(statements)

    assert migration.revision == "20261031_23"
    assert migration.down_revision == "20261031_22"
    assert "whatsapp_consent_customer_decisions" in script
    assert "decide_whatsapp_consent_request" in script
    assert "set_whatsapp_consent_campaign_message_details" in script
    assert "record_whatsapp_campaign_identity_review" in script
    assert "record_whatsapp_campaign_materials_review" in script
    assert "required_materials_review_reference" in script
    assert "GRANT SELECT ON public.lead_assignments TO consent_owner" in script
    grant_create = script.index(
        "GRANT CREATE ON SCHEMA public TO consent_owner"
    )
    create_decisions = script.index(
        "CREATE TABLE public.whatsapp_consent_customer_decisions"
    )
    revoke_create = script.index(
        "REVOKE CREATE ON SCHEMA public FROM consent_owner"
    )
    assert grant_create < create_decisions < revoke_create
    assert "GRANT CREATE ON SCHEMA public TO PUBLIC" not in script
    assert "RESET ROLE" in script
    assert "DROP TABLE" not in script
    with pytest.raises(RuntimeError, match="forward-only"):
        migration.downgrade()


def test_request_issuance_migration_enforces_actor_and_phone_binding(
    monkeypatch,
):
    from importlib import import_module

    migration = import_module(
        "backend.alembic.versions."
        "20261101_24_secure_consent_request_issuance"
    )
    statements = []

    class Operations:
        def execute(self, statement):
            statements.append(str(statement))

    monkeypatch.setattr(migration, "op", Operations())
    migration.upgrade()
    script = "\n".join(statements)

    assert migration.revision == "20261101_24"
    assert migration.down_revision == "20261031_23"
    assert "CREATE OR REPLACE FUNCTION public.create_whatsapp_consent_request" in script
    assert "public.lead_assignments" in script
    assert "assignment.unassigned_at IS NULL" in script
    assert "Consent request phone does not match the lead" in script
    assert "initiated_by_user_id" in script
    assert "'crm_manual_link'" in script
    assert "GRANT CREATE ON SCHEMA public TO consent_owner" in script
    assert "REVOKE CREATE ON SCHEMA public FROM consent_owner" in script
    assert "GRANT CREATE ON SCHEMA public TO PUBLIC" not in script
    assert "RESET ROLE" in script
    with pytest.raises(RuntimeError, match="forward-only"):
        migration.downgrade()


def test_api_status_never_infers_permission_from_existing_leads(monkeypatch):
    monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", "false")

    class StatusConnection:
        def __init__(self):
            self.calls = 0

        def execute(self, statement, params=None):
            sql = str(statement)
            self.calls += 1
            if "SELECT campaign_id, status" in sql:
                return Result(row={"campaign_id": 77, "status": "active"})
            if "FROM public.whatsapp_consent_campaigns" in sql:
                raise AssertionError("permission lookup must fail before DB access")
            raise AssertionError(sql)

    connection = StatusConnection()
    monkeypatch.setattr(consent, "engine", ConsentEngine(connection))
    app = TestClient(main.app)
    main.app.dependency_overrides[consent.admin_user] = lambda: {
        "user_id": 1,
        "user_type_id": 1,
        "status": 1,
    }

    response = app.get("/whatsapp-consent/campaigns/test/status/83")

    assert response.status_code == 200
    assert response.json() == {
        "campaign_key": "test",
        "lead_id": 83,
        "allowed": False,
        "reason": "whatsapp_followups_disabled",
    }
    assert connection.calls == 1


def test_consent_migration_defines_empty_append_only_infrastructure(monkeypatch):
    from importlib import import_module

    migration = import_module(
        "backend.alembic.versions.20261028_19_whatsapp_consent"
    )
    statements = []

    class Operations:
        def execute(self, statement):
            statements.append(str(statement))

    monkeypatch.setattr(migration, "op", Operations())
    migration.upgrade()
    script = "\n".join(statements)

    assert migration.down_revision == "20261027_18"
    assert "whatsapp_consent_campaigns" in script
    assert "whatsapp_consent_requests" in script
    assert "whatsapp_consent_events" in script
    assert "whatsapp_consent_staff_evidence" in script
    assert "whatsapp_consent_global_opt_outs" in script
    assert "ADD COLUMN campaign_id BIGINT" in script
    assert "ADD COLUMN direction TEXT" in script
    assert "ADD COLUMN sender_e164 VARCHAR(15)" in script
    assert "ON CONFLICT DO NOTHING" in script
    assert "record_whatsapp_customer_stop" in script
    assert "create_whatsapp_consent_campaign" in script
    assert "approve_whatsapp_consent_campaign" in script
    assert "CREATE EXTENSION pgcrypto WITH SCHEMA consent_crypto" in script
    assert "OWNER TO consent_owner" in script
    assert "TO consent_runtime" in script
    assert "record_whatsapp_staff_consent_event" in script
    assert "message_row.direction IS DISTINCT FROM 'inbound'" in script
    assert "request_row.expires_at <= accepted_time" in script
    assert "Campaign activation is unavailable in this migration" in script
    assert not any(
        statement.lstrip().startswith(("INSERT INTO", "UPDATE "))
        for statement in statements
    )
    assert "DROP TABLE" not in script

    with pytest.raises(RuntimeError, match="forward-only"):
        migration.downgrade()


def test_opt_out_classifier_migration_is_next_forward_revision(monkeypatch):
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

    assert migration.revision == "20261031_22"
    assert migration.down_revision == "20261030_21"
    assert "CREATE FUNCTION public.is_whatsapp_opt_out_message" in script
    assert "public.is_whatsapp_opt_out_message(" in script
    assert "record_verified_whatsapp_inbound" in script
    assert "opt_out_detected" in script
    assert "OWNER TO consent_owner" in script
    assert "TO consent_runtime" in script
    with pytest.raises(RuntimeError, match="forward-only"):
        migration.downgrade()
