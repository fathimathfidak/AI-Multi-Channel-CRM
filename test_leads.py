from datetime import datetime, timedelta

from fastapi.testclient import TestClient

import backend.main as main
import backend.leads as leads


ADMIN = {"user_id": 10, "user_type_id": 1, "status": 1}


class FakeResult:
    def __init__(self, *, count=None, rows=None):
        self.count = count
        self.rows = rows or []

    def scalar_one(self):
        return self.count

    def first(self):
        return self.rows[0] if self.rows else None

    def mappings(self):
        return self

    def all(self):
        return self.rows


class FakeConnection:
    def __init__(self, rows, total_count):
        self.rows = rows
        self.total_count = total_count
        self.calls = 0
        self.statements = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, _statement):
        self.statements.append(_statement)
        self.calls += 1
        if self.calls == 1:
            return FakeResult(count=self.total_count)
        return FakeResult(rows=self.rows)


class FakeEngine:
    def __init__(self, rows, total_count):
        self.connection = FakeConnection(rows, total_count)

    def connect(self):
        return self.connection


class FakeInspector:
    def __init__(self, columns):
        self.columns = columns

    def get_columns(self, _table_name, schema=None):
        assert schema == "public"
        return [{"name": name} for name in self.columns]


class MutationConnection:
    def __init__(self, phone_rows=None, unresolved_stop=False):
        self.update_statement = None
        self.phone_rows = phone_rows or []
        self.unresolved_stop = unresolved_stop

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement, _parameters=None):
        sql = str(statement)
        if "pg_advisory_xact_lock" in sql:
            return FakeResult()
        if "opt_out_detected IS TRUE" in sql:
            return FakeResult(count=self.unresolved_stop)
        if "canonical_phone" in sql and "SELECT" in sql:
            return FakeResult(rows=self.phone_rows)
        if statement.is_select:
            return FakeResult(rows=[(1,)])
        self.update_statement = statement
        return type("MutationResult", (), {"rowcount": 1})()


class MutationEngine:
    def __init__(self, phone_rows=None, unresolved_stop=False):
        self.connection = MutationConnection(phone_rows, unresolved_stop)

    def connect(self):
        return self.connection

    def begin(self):
        return self.connection


class IdentityResult:
    def __init__(self, *, rows=None, scalar=None):
        self.rows = rows or []
        self.scalar = scalar

    def mappings(self):
        return self

    def first(self):
        return self.rows[0] if self.rows else None

    def all(self):
        return self.rows

    def scalar_one(self):
        return self.scalar


class IdentityReviewConnection:
    def __init__(
        self,
        *,
        phone="+442079460018",
        canonical_phone=None,
        other_leads=(),
        event=None,
        reconciliation_result="reconciled",
    ):
        self.phone = phone
        self.canonical_phone = canonical_phone
        self.other_leads = list(other_leads)
        self.event = event
        self.reconciliation_result = reconciliation_result
        self.review_parameters = None
        self.message_parameters = None

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement, parameters=None):
        sql = str(statement)
        if "SELECT phone, canonical_phone" in sql:
            rows = [{
                "phone": self.phone,
                "canonical_phone": self.canonical_phone,
            }]
            return IdentityResult(rows=rows)
        if "SELECT lead_id, phone, canonical_phone" in sql:
            return IdentityResult(rows=self.other_leads)
        if "SELECT lead_id" in sql and "FROM public.leads" in sql:
            return IdentityResult(rows=[(42,)])
        if "pg_advisory_xact_lock" in sql:
            return IdentityResult()
        if "apply_lead_canonical_phone_review" in sql:
            self.review_parameters = parameters
            return IdentityResult(scalar="verified")
        if (
            "SELECT count(*)" in sql
            and "FROM public.whatsapp_processed_messages" in sql
        ):
            return IdentityResult(scalar=1)
        if "FROM public.whatsapp_processed_messages" in sql:
            return IdentityResult(rows=[self.event] if self.event else [])
        if "reconcile_verified_whatsapp_message" in sql:
            self.reconciliation_parameters = parameters
            return IdentityResult(scalar=self.reconciliation_result)
        if "INSERT INTO public.lead_messages" in sql:
            self.message_parameters = parameters
            return IdentityResult()
        raise AssertionError(f"Unexpected SQL: {sql}")


class IdentityReviewEngine:
    def __init__(self, connection):
        self.connection = connection

    def begin(self):
        return self.connection

    def connect(self):
        return self.connection


def lead_row(
    lead_id,
    created_at,
    *,
    canonical_phone=None,
    source_name="Meta Ads",
    priority_name="HOT",
):
    return {
        "lead_id": lead_id,
        "company": f"Company {lead_id}",
        "name": f"Lead {lead_id}",
        "email": f"lead{lead_id}@example.com",
        "phone": None,
        "canonical_phone": canonical_phone,
        "source": "legacy source",
        "message": None,
        "campaign_id": None,
        "location": "London",
        "priority_id": 1,
        "market_source_id": 1,
        "created_at": created_at,
        "updated_at": created_at,
        "source_name": source_name,
        "priority_name": priority_name,
    }


def client_with_admin(
    monkeypatch,
    rows,
    total_count,
    *,
    has_canonical_phone=True,
    fake_engine=None,
):
    if fake_engine is None:
        fake_engine = FakeEngine(rows, total_count)
    monkeypatch.setattr(leads, "engine", fake_engine)
    columns = ["lead_id", "canonical_phone"] if has_canonical_phone else [
        "lead_id",
    ]
    monkeypatch.setattr(leads, "inspect", lambda _engine: FakeInspector(columns))
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN
    return TestClient(main.app)


def teardown_function():
    main.app.dependency_overrides.clear()


def test_unauthenticated_admin_leads_is_rejected():
    response = TestClient(main.app).get("/admin/leads")
    assert response.status_code == 401


def test_admin_leads_returns_joined_labels_latest_first(monkeypatch):
    newest = datetime(2026, 9, 5, 12, 0)
    rows = [
        lead_row(
            2,
            newest,
            canonical_phone="+14155552671",
            source_name="WhatsApp",
            priority_name="WARM",
        ),
        lead_row(1, newest - timedelta(days=1)),
    ]
    response = client_with_admin(monkeypatch, rows, 2).get("/admin/leads")

    assert response.status_code == 200
    body = response.json()
    assert [lead["lead_id"] for lead in body["leads"]] == [2, 1]
    assert body["leads"][0]["source"] == "WhatsApp"
    assert body["leads"][0]["priority"] == "WARM"
    assert body["leads"][0]["canonical_phone"] == "+14155552671"
    assert body["current_page"] == 1
    assert body["page_size"] == 50
    assert body["total_count"] == 2
    assert body["total_pages"] == 1
    assert body["has_next"] is False
    assert body["has_previous"] is False


def test_admin_leads_limits_page_size_to_fifty(monkeypatch):
    response = client_with_admin(monkeypatch, [], 75).get(
        "/admin/leads?page=1&page_size=51"
    )
    assert response.status_code == 422


def test_admin_leads_page_two_returns_next_older_page(monkeypatch):
    rows = [lead_row(51, datetime(2026, 8, 1))]
    response = client_with_admin(monkeypatch, rows, 51).get(
        "/admin/leads?page=2&page_size=50"
    )

    assert response.status_code == 200
    body = response.json()
    assert [lead["lead_id"] for lead in body["leads"]] == [51]
    assert body["current_page"] == 2
    assert body["total_pages"] == 2
    assert body["has_previous"] is True
    assert body["has_next"] is False


def test_admin_leads_empty_table(monkeypatch):
    response = client_with_admin(monkeypatch, [], 0).get("/admin/leads")
    assert response.status_code == 200
    assert response.json() == {
        "leads": [],
        "current_page": 1,
        "page_size": 50,
        "total_count": 0,
        "total_pages": 0,
        "has_next": False,
        "has_previous": False,
    }


def test_admin_leads_loads_when_canonical_phone_column_is_not_migrated(
    monkeypatch,
):
    created_at = datetime(2026, 9, 5, 12, 0)
    fake_engine = FakeEngine([lead_row(1, created_at)], 1)
    client = client_with_admin(
        monkeypatch,
        fake_engine.connection.rows,
        1,
        has_canonical_phone=False,
        fake_engine=fake_engine,
    )

    response = client.get("/admin/leads")

    assert response.status_code == 200
    assert response.json()["leads"][0]["canonical_phone"] is None
    lead_query = str(fake_engine.connection.statements[1])
    assert "leads.canonical_phone" not in lead_query


def test_lead_mutations_require_admin():
    client = TestClient(main.app)
    assert client.patch(
        "/admin/leads/1", json={"name": "Updated"}).status_code == 401
    assert client.delete("/admin/leads/1").status_code == 401
    assert client.post(
        "/admin/leads/1/canonical-phone-review",
        json={
            "phone_snapshot": "+14155552671",
            "evidence_reference": "identity-review/CRM-1",
        },
    ).status_code == 401
    assert client.post(
        "/admin/whatsapp/unlinked-messages/wamid.synthetic/reconcile",
        json={
            "lead_id": 1,
            "evidence_reference": "identity-review/CRM-1",
        },
    ).status_code == 401
    assert client.get(
        "/admin/whatsapp/unlinked-messages"
    ).status_code == 401


def test_admin_can_update_and_delete_lead(monkeypatch):
    monkeypatch.setattr(leads, "engine", MutationEngine())
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN
    client = TestClient(main.app)

    update_response = client.patch(
        "/admin/leads/1",
        json={"name": "Updated", "market_source_id": 4, "priority_id": 2},
    )
    delete_response = client.delete("/admin/leads/1")

    assert update_response.status_code == 200
    assert update_response.json() == {"updated": True, "lead_id": 1}
    assert delete_response.status_code == 200
    assert delete_response.json() == {"deleted": True, "lead_id": 1}


def test_admin_can_update_lead_with_trimmed_spaced_name(monkeypatch):
    engine = MutationEngine()
    monkeypatch.setattr(leads, "engine", engine)
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN

    response = TestClient(main.app).patch(
        "/admin/leads/1", json={"name": "  John Mathew  "}
    )

    assert response.status_code == 200
    assert engine.connection.update_statement.compile().params["name"] == (
        "John Mathew"
    )


def test_admin_lead_update_rejects_invalid_name(monkeypatch):
    engine = MutationEngine()
    monkeypatch.setattr(leads, "engine", engine)
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN

    response = TestClient(main.app).patch(
        "/admin/leads/1", json={"name": "Lead@123"}
    )

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "Please enter a valid lead name using letters only."
    )
    assert engine.connection.update_statement is None


def test_admin_lead_phone_update_stores_canonical_e164(monkeypatch):
    engine = MutationEngine()
    monkeypatch.setattr(leads, "engine", engine)
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN

    response = TestClient(main.app).patch(
        "/admin/leads/1",
        json={"phone": "+1 415 555 2671"},
    )

    assert response.status_code == 200
    params = engine.connection.update_statement.compile().params
    assert params["phone"] == "+14155552671"
    assert params["canonical_phone"] == "+14155552671"


def test_admin_lead_phone_update_rejects_local_number(monkeypatch):
    engine = MutationEngine()
    monkeypatch.setattr(leads, "engine", engine)
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN

    response = TestClient(main.app).patch(
        "/admin/leads/1",
        json={"phone": "4155552671"},
    )

    assert response.status_code == 422
    assert engine.connection.update_statement is None


def test_admin_lead_phone_update_rejects_existing_canonical_identity(
    monkeypatch,
):
    engine = MutationEngine([
        (42, "+14155552671", "+14155552671"),
    ])
    monkeypatch.setattr(leads, "engine", engine)
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN

    response = TestClient(main.app).patch(
        "/admin/leads/1",
        json={"phone": "+1 415 555 2671"},
    )

    assert response.status_code == 409
    assert engine.connection.update_statement is None


def test_admin_lead_phone_update_blocks_unlinked_customer_stop(monkeypatch):
    engine = MutationEngine(unresolved_stop=True)
    monkeypatch.setattr(leads, "engine", engine)
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN

    response = TestClient(main.app).patch(
        "/admin/leads/1",
        json={"phone": "+1 415 555 2671"},
    )

    assert response.status_code == 409
    assert "STOP" in response.json()["detail"]
    assert engine.connection.update_statement is None


def test_admin_reviews_legacy_national_phone_without_rewriting_snapshot(
    monkeypatch,
):
    connection = IdentityReviewConnection(phone="020 7946 0018")
    monkeypatch.setattr(
        leads,
        "engine",
        IdentityReviewEngine(connection),
    )
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN

    response = TestClient(main.app).post(
        "/admin/leads/42/canonical-phone-review",
        json={
            "phone_snapshot": "020 7946 0018",
            "verified_region": "GB",
            "evidence_reference": "identity-review/CRM-42",
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        "status": "verified",
        "lead_id": 42,
        "canonical_phone": "+442079460018",
    }
    assert connection.review_parameters["phone_snapshot"] == "020 7946 0018"
    assert connection.review_parameters["verified_region"] == "GB"
    assert connection.review_parameters["reviewer_user_id"] == ADMIN["user_id"]


def test_legacy_phone_review_rejects_missing_country_information(monkeypatch):
    connection = IdentityReviewConnection(phone="020 7946 0018")
    monkeypatch.setattr(
        leads,
        "engine",
        IdentityReviewEngine(connection),
    )
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN

    response = TestClient(main.app).post(
        "/admin/leads/42/canonical-phone-review",
        json={
            "phone_snapshot": "020 7946 0018",
            "evidence_reference": "identity-review/CRM-42",
        },
    )

    assert response.status_code == 422
    assert connection.review_parameters is None


def test_legacy_phone_review_rejects_canonical_collision(monkeypatch):
    connection = IdentityReviewConnection(
        phone="020 7946 0018",
        other_leads=[(17, "+442079460018", None)],
    )
    monkeypatch.setattr(
        leads,
        "engine",
        IdentityReviewEngine(connection),
    )
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN

    response = TestClient(main.app).post(
        "/admin/leads/42/canonical-phone-review",
        json={
            "phone_snapshot": "020 7946 0018",
            "verified_region": "GB",
            "evidence_reference": "identity-review/CRM-42",
        },
    )

    assert response.status_code == 409
    assert connection.review_parameters is None


def test_legacy_phone_review_rejects_same_unresolved_national_number(
    monkeypatch,
):
    connection = IdentityReviewConnection(
        phone="020 7946 0018",
        other_leads=[(17, "020-7946-0018", None)],
    )
    monkeypatch.setattr(
        leads,
        "engine",
        IdentityReviewEngine(connection),
    )
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN

    response = TestClient(main.app).post(
        "/admin/leads/42/canonical-phone-review",
        json={
            "phone_snapshot": "020 7946 0018",
            "verified_region": "GB",
            "evidence_reference": "identity-review/CRM-42",
        },
    )

    assert response.status_code == 409
    assert connection.review_parameters is None


def test_admin_reconciles_verified_unlinked_message_with_content_notice(
    monkeypatch,
):
    occurred_at = datetime(2026, 11, 1, 10, 0)
    connection = IdentityReviewConnection(
        event={
            "lead_id": None,
            "provider_event_at": occurred_at,
            "received_at": occurred_at,
        },
    )
    monkeypatch.setattr(
        leads,
        "engine",
        IdentityReviewEngine(connection),
    )
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN

    response = TestClient(main.app).post(
        "/admin/whatsapp/unlinked-messages/wamid.synthetic/reconcile",
        json={
            "lead_id": 42,
            "evidence_reference": "identity-review/CRM-42",
        },
    )

    assert response.status_code == 200
    assert response.json() == {"status": "reconciled", "lead_id": 42}
    assert connection.reconciliation_parameters["reviewer_user_id"] == 10
    assert connection.message_parameters["lead_id"] == 42
    assert "original content was not retained" in (
        connection.message_parameters["message_text"]
    )


def test_admin_message_reconciliation_rejects_mismatched_identity(monkeypatch):
    connection = IdentityReviewConnection(
        event={
            "lead_id": None,
            "provider_event_at": datetime(2026, 11, 1, 10, 0),
            "received_at": datetime(2026, 11, 1, 10, 0),
        },
        reconciliation_result="identity_mismatch",
    )
    monkeypatch.setattr(
        leads,
        "engine",
        IdentityReviewEngine(connection),
    )
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN

    response = TestClient(main.app).post(
        "/admin/whatsapp/unlinked-messages/wamid.synthetic/reconcile",
        json={
            "lead_id": 42,
            "evidence_reference": "identity-review/CRM-42",
        },
    )

    assert response.status_code == 409
    assert connection.message_parameters is None


def test_admin_lists_only_minimal_verified_unlinked_message_metadata(
    monkeypatch,
):
    occurred_at = datetime(2026, 11, 1, 10, 0)
    connection = IdentityReviewConnection(
        event={
            "message_id": "wamid.synthetic",
            "sender_e164": "442079460018",
            "message_type": "text",
            "opt_out_detected": False,
            "provider_event_at": occurred_at,
            "ingested_at": occurred_at,
        },
    )
    monkeypatch.setattr(
        leads,
        "engine",
        IdentityReviewEngine(connection),
    )
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN

    response = TestClient(main.app).get(
        "/admin/whatsapp/unlinked-messages"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total_count"] == 1
    assert body["messages"] == [
        {
            "message_id": "wamid.synthetic",
            "sender_e164": "442079460018",
            "message_type": "text",
            "opt_out_detected": False,
            "provider_event_at": occurred_at.isoformat(),
            "ingested_at": occurred_at.isoformat(),
        }
    ]
