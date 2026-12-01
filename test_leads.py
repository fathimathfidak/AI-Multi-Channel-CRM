from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import backend.auth as auth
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
    def __init__(
        self,
        phone_rows=None,
        unresolved_stop=False,
        current_phone=None,
    ):
        self.update_statement = None
        self.phone_rows = phone_rows or []
        self.unresolved_stop = unresolved_stop
        self.current_phone = current_phone

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement, _parameters=None):
        sql = str(statement)
        if "FOR UPDATE" in sql:
            return FakeResult(rows=[(self.current_phone,)])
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
    def __init__(
        self,
        phone_rows=None,
        unresolved_stop=False,
        current_phone=None,
    ):
        self.connection = MutationConnection(
            phone_rows,
            unresolved_stop,
            current_phone,
        )

    def connect(self):
        return self.connection

    def begin(self):
        return self.connection


class FakeIdentifierPreparer:
    def quote(self, identifier):
        return f'"{identifier.replace(chr(34), chr(34) * 2)}"'


class DeleteConnection:
    def __init__(self, *, lead_exists=True, related_records=()):
        self.lead_exists = lead_exists
        self.related_records = set(related_records)
        self.statements = []
        self.dialect = type(
            "FakeDialect",
            (),
            {"identifier_preparer": FakeIdentifierPreparer()},
        )()
        self.commits = 0
        self.rollbacks = 0

    def execute(self, statement, parameters=None):
        sql = str(statement)
        self.statements.append((sql, parameters))
        if "FOR UPDATE" in sql:
            return FakeResult(
                rows=[(1,)] if self.lead_exists else [],
            )
        if "FROM pg_constraint" in sql:
            return FakeResult(
                rows=[
                    {
                        "schema_name": schema,
                        "table_name": table,
                        "column_name": column,
                    }
                    for schema, table, column in self.related_records
                ],
            )
        if "SELECT EXISTS" in sql:
            has_related_rows = any(
                f'"{table}"' in sql and f'"{column}"' in sql
                for _schema, table, column in self.related_records
            )
            return FakeResult(count=has_related_rows)
        if statement.is_delete:
            self.lead_exists = False
            return type("DeleteResult", (), {"rowcount": 1})()
        raise AssertionError(f"Unexpected SQL: {sql}")


class DeleteEngine:
    def __init__(self, *, lead_exists=True, related_records=()):
        self.connection = DeleteConnection(
            lead_exists=lead_exists,
            related_records=related_records,
        )

    def begin(self):
        return DeleteTransaction(self.connection)


class DeleteTransaction:
    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        return self.connection

    def __exit__(self, exception_type, *_args):
        if exception_type is None:
            self.connection.commits += 1
        else:
            self.connection.rollbacks += 1
        return False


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


class ManualLeadCursor:
    def __init__(self, source_rows):
        self.source_rows = source_rows
        self.statements = []
        self.insert_parameters = None
        self.next_one = None
        self.next_all = None

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement, parameters=None):
        sql = str(statement)
        self.statements.append((sql, parameters))
        if (
            sql.startswith("SET LOCAL crm.timestamp_convention")
            or sql.startswith("SELECT set_config('crm.timestamp_transaction_id'")
        ):
            return
        if "FROM public.market_sources" in sql:
            self.next_all = self.source_rows
        elif "INSERT INTO public.leads" in sql:
            self.insert_parameters = parameters
            self.next_one = (321,)
        elif "FROM public.priority" in sql:
            self.next_one = (1,)
        else:
            raise AssertionError(f"Unexpected SQL: {sql}")

    def fetchall(self):
        rows = self.next_all
        self.next_all = None
        return rows

    def fetchone(self):
        row = self.next_one
        self.next_one = None
        return row


class ManualLeadConnection:
    def __init__(self, source_rows):
        self.cursor_instance = ManualLeadCursor(source_rows)
        self.commits = 0
        self.rollbacks = 0
        self.closed = False

    def cursor(self):
        return self.cursor_instance

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


class ManualLeadEngine:
    def __init__(self, source_rows):
        self.connection = ManualLeadConnection(source_rows)

    def raw_connection(self):
        return self.connection


def lead_row(
    lead_id,
    created_at,
    *,
    canonical_phone=None,
    assigned_to_salesperson_id=None,
    assigned_to_name=None,
    assigned_to_is_active=None,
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
        "assigned_to_salesperson_id": assigned_to_salesperson_id,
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
        "assigned_to_name": assigned_to_name,
        "assigned_to_is_active": assigned_to_is_active,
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


def test_admin_leads_return_latest_active_sales_person_or_unassigned(
    monkeypatch,
):
    rows = [
        lead_row(
            3,
            datetime(2026, 9, 15, 12, 0),
            assigned_to_salesperson_id=22,
            assigned_to_name="Reassigned Sales Person",
            assigned_to_is_active=True,
        ),
        lead_row(
            2,
            datetime(2026, 9, 14, 12, 0),
            assigned_to_name=None,
        ),
        lead_row(
            1,
            datetime(2026, 9, 13, 12, 0),
            assigned_to_salesperson_id=23,
            assigned_to_name="Inactive Sales Person",
            assigned_to_is_active=False,
        ),
    ]
    fake_engine = FakeEngine(rows, len(rows))
    response = client_with_admin(
        monkeypatch,
        rows,
        len(rows),
        fake_engine=fake_engine,
    ).get("/admin/leads")

    assert response.status_code == 200
    assert [
        lead["assigned_to_name"] for lead in response.json()["leads"]
    ] == [
        "Reassigned Sales Person",
        None,
        "Inactive Sales Person",
    ]
    assert [
        lead["assigned_to_salesperson_id"]
        for lead in response.json()["leads"]
    ] == [22, None, 23]
    assert [
        lead["assigned_to_is_active"]
        for lead in response.json()["leads"]
    ] == [True, None, False]
    lead_sql = str(fake_engine.connection.statements[1])
    assert "leads.assigned_to_salesperson_id" in lead_sql
    assert "leads.assigned_to_salesperson_id = assigned_sales_person.user_id" in lead_sql
    assert "assigned_sales_person.status" in lead_sql
    assert "current_lead_assignment" not in lead_sql
    assert "current_lead_sales_person" not in lead_sql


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


def test_admin_leads_combines_filters_before_paginating(monkeypatch):
    fake_engine = FakeEngine(
        [lead_row(51, datetime(2026, 9, 15, 12, 0))],
        51,
    )
    client = client_with_admin(
        monkeypatch,
        fake_engine.connection.rows,
        51,
        fake_engine=fake_engine,
    )

    response = client.get(
        "/admin/leads?page=2&page_size=10&search=Jamie+Smith"
        "&market_source_id=5&priority_id=2"
        "&from_date=2026-09-01&to_date=2026-09-30"
        "&assignment_status=assigned&salesperson_id=22"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["current_page"] == 2
    assert body["page_size"] == 10
    assert body["total_count"] == 51
    assert body["total_pages"] == 6
    count_sql, leads_sql = map(str, fake_engine.connection.statements)
    for sql in (count_sql, leads_sql):
        assert all(
            f"leads.{field}" in sql
            for field in ("name", "phone", "email", "company")
        )
        assert "leads.market_source_id" in sql
        assert "leads.priority_id" in sql
        assert "leads.created_at" in sql
        assert "lead_assignments.unassigned_at IS NULL" in sql
        assert "lead_assignments.user_id" in sql
        assert "Jamie Smith" not in sql

    count_params = fake_engine.connection.statements[0].compile().params
    lead_params = fake_engine.connection.statements[1].compile().params
    assert "%Jamie Smith%" in count_params.values()
    assert 5 in count_params.values()
    assert 2 in count_params.values()
    assert 22 in count_params.values()
    assert "%Jamie Smith%" in lead_params.values()
    assert 10 in lead_params.values()


def test_admin_leads_rejects_conflicting_assignment_filters(monkeypatch):
    fake_engine = FakeEngine([], 0)
    client = client_with_admin(
        monkeypatch,
        [],
        0,
        fake_engine=fake_engine,
    )

    response = client.get(
        "/admin/leads?assignment_status=unassigned&salesperson_id=22"
    )

    assert response.status_code == 422
    assert fake_engine.connection.calls == 0


@pytest.mark.parametrize(
    ("assignment_status", "is_unassigned"),
    [("assigned", False), ("unassigned", True)],
)
def test_admin_assignment_state_filters_use_active_assignments(
    monkeypatch,
    assignment_status,
    is_unassigned,
):
    fake_engine = FakeEngine([], 0)
    client = client_with_admin(
        monkeypatch,
        [],
        0,
        fake_engine=fake_engine,
    )

    response = client.get(
        f"/admin/leads?assignment_status={assignment_status}"
    )

    assert response.status_code == 200
    sql = str(fake_engine.connection.statements[0]).upper()
    assert "EXISTS" in sql
    assert "LEAD_ASSIGNMENTS.UNASSIGNED_AT IS NULL" in sql
    assert ("NOT" in sql) is is_unassigned


def test_admin_leads_rejects_reversed_date_range(monkeypatch):
    fake_engine = FakeEngine([], 0)
    client = client_with_admin(
        monkeypatch,
        [],
        0,
        fake_engine=fake_engine,
    )

    response = client.get(
        "/admin/leads?from_date=2026-09-30&to_date=2026-09-01"
    )

    assert response.status_code == 422
    assert fake_engine.connection.calls == 0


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


def test_admin_lead_options_include_active_salespersons(monkeypatch):
    class OptionsConnection:
        def __init__(self):
            self.statements = []

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, statement):
            sql = str(statement)
            self.statements.append(sql)
            if "market_sources" in sql:
                rows = [{"market_source_id": 5, "name": "WhatsApp"}]
            elif "priority" in sql:
                rows = [{"priority_id": 2, "name": "HOT"}]
            else:
                rows = [{
                    "user_id": 22,
                    "first_name": "Jamie",
                    "last_name": "Smith",
                }]
            return FakeResult(rows=rows)

    class OptionsEngine:
        def __init__(self):
            self.connection = OptionsConnection()

        def connect(self):
            return self.connection

    engine = OptionsEngine()
    monkeypatch.setattr(leads, "engine", engine)
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN

    response = TestClient(main.app).get("/admin/lead-options")

    assert response.status_code == 200
    assert response.json()["market_sources"] == [
        {"market_source_id": 5, "name": "WhatsApp"},
    ]
    assert response.json()["priorities"] == [
        {"priority_id": 2, "name": "HOT"},
    ]
    assert response.json()["sales_persons"] == [{
        "user_id": 22,
        "first_name": "Jamie",
        "last_name": "Smith",
    }]
    sales_person_query = engine.connection.statements[-1]
    assert "users.user_type_id" in sales_person_query
    assert "users.status" in sales_person_query
    assert "users.password" not in sales_person_query


def test_lead_mutations_require_admin():
    client = TestClient(main.app)
    assert client.post(
        "/admin/leads",
        json={"name": "Manual Lead"},
    ).status_code == 401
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


def test_admin_creates_and_assigns_manual_lead_in_one_transaction(
    monkeypatch,
):
    engine = ManualLeadEngine([(7,)])
    monkeypatch.setattr(leads, "engine", engine)
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN
    assignments = []
    monkeypatch.setattr(
        leads,
        "assign_lead_and_notify",
        lambda cursor, lead_id: assignments.append((cursor, lead_id)),
    )

    response = TestClient(main.app).post(
        "/admin/leads",
        json={
            "name": "  Manual Contact  ",
            "company": " Example Co ",
            "email": "contact@example.com",
            "priority_id": 1,
        },
    )

    assert response.status_code == 201
    assert response.json() == {"created": True, "lead_id": 321}
    assert engine.connection.commits == 1
    assert engine.connection.rollbacks == 0
    assert assignments == [(engine.connection.cursor_instance, 321)]
    params = engine.connection.cursor_instance.insert_parameters
    assert params["name"] == "Manual Contact"
    assert params["company"] == "Example Co"
    assert params["market_source_id"] == 7
    assert params["source"] == "Manual Lead imports"
    assert params["priority_id"] == 1
    source_query = engine.connection.cursor_instance.statements[0]
    assert "WHERE name = %s" in source_query[0]
    assert source_query[1] == ("Manual Lead imports",)
    assert engine.connection.closed is True


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "Invalid123"},
        {"name": "Manual Contact", "email": "not-an-email"},
        {"name": "Manual Contact", "phone": "4155552671"},
    ],
)
def test_manual_lead_rejects_invalid_contact_values(monkeypatch, payload):
    engine = ManualLeadEngine([(7,)])
    monkeypatch.setattr(leads, "engine", engine)
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN

    response = TestClient(main.app).post("/admin/leads", json=payload)

    assert response.status_code == 422
    assert engine.connection.cursor_instance.statements == []


@pytest.mark.parametrize("source_rows", [[], [(7,), (8,)]])
def test_manual_lead_source_must_resolve_to_one_existing_row(
    monkeypatch,
    source_rows,
):
    engine = ManualLeadEngine(source_rows)
    monkeypatch.setattr(leads, "engine", engine)
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN
    monkeypatch.setattr(
        leads,
        "assign_lead_and_notify",
        lambda *_args: pytest.fail("Assignment must not run"),
    )

    response = TestClient(main.app).post(
        "/admin/leads",
        json={"name": "Manual Contact"},
    )

    assert response.status_code == 503
    assert "missing or ambiguous" in response.json()["detail"]
    assert engine.connection.commits == 0
    assert engine.connection.rollbacks == 1
    assert engine.connection.cursor_instance.insert_parameters is None


def test_manual_lead_insert_rolls_back_when_assignment_fails(monkeypatch):
    engine = ManualLeadEngine([(7,)])
    monkeypatch.setattr(leads, "engine", engine)
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN

    def fail_assignment(_cursor, _lead_id):
        raise leads.LeadAssignmentError("No active Sales Agent is available.")

    monkeypatch.setattr(leads, "assign_lead_and_notify", fail_assignment)

    response = TestClient(main.app).post(
        "/admin/leads",
        json={"name": "Manual Contact"},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "Unable to assign the new lead."
    assert engine.connection.cursor_instance.insert_parameters is not None
    assert engine.connection.commits == 0
    assert engine.connection.rollbacks == 1


def test_admin_can_update_and_delete_lead(monkeypatch):
    monkeypatch.setattr(leads, "engine", MutationEngine())
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN
    client = TestClient(main.app)

    update_response = client.patch(
        "/admin/leads/1",
        json={"name": "Updated", "market_source_id": 4, "priority_id": 2},
    )
    delete_engine = DeleteEngine()
    monkeypatch.setattr(leads, "engine", delete_engine)
    delete_response = client.delete("/admin/leads/1")
    already_deleted_response = client.delete("/admin/leads/1")

    assert update_response.status_code == 200
    assert update_response.json() == {"updated": True, "lead_id": 1}
    assert delete_response.status_code == 200
    assert delete_response.json() == {"deleted": True, "lead_id": 1}
    assert already_deleted_response.status_code == 404
    assert already_deleted_response.json()["detail"] == "Lead not found"
    assert delete_engine.connection.commits == 1
    assert delete_engine.connection.rollbacks == 1


@pytest.mark.parametrize("user_type_id", [auth.SALES_PERSON_USER_TYPE_ID,
                                          auth.BUSINESS_MANAGER_USER_TYPE_ID])
def test_non_admin_roles_cannot_delete_lead(monkeypatch, user_type_id):
    main.app.dependency_overrides[auth.current_user] = lambda: {
        **ADMIN,
        "user_type_id": user_type_id,
    }

    response = TestClient(main.app).delete("/admin/leads/1")

    assert response.status_code == 403


def test_admin_delete_returns_404_for_unknown_lead(monkeypatch):
    engine = DeleteEngine(lead_exists=False)
    monkeypatch.setattr(leads, "engine", engine)
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN

    response = TestClient(main.app).delete("/admin/leads/999")

    assert response.status_code == 404
    assert response.json()["detail"] == "Lead not found"
    assert engine.connection.commits == 0
    assert engine.connection.rollbacks == 1


def test_admin_delete_rolls_back_when_related_messages_exist(monkeypatch):
    engine = DeleteEngine(
        related_records=[
            ("public", "lead_messages", "message_lead_id"),
        ],
    )
    monkeypatch.setattr(leads, "engine", engine)
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN

    response = TestClient(main.app).delete("/admin/leads/1")

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Lead cannot be deleted because related records exist. "
        "Remove or archive those records first."
    )
    assert engine.connection.commits == 0
    assert engine.connection.rollbacks == 1
    assert not any(
        "DELETE FROM" in statement
        for statement, _parameters in engine.connection.statements
    )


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


def test_admin_lead_update_preserves_unchanged_legacy_phone(monkeypatch):
    legacy_phone = "020 7946 0018"
    engine = MutationEngine(current_phone=legacy_phone)
    monkeypatch.setattr(leads, "engine", engine)
    main.app.dependency_overrides[leads.admin_user] = lambda: ADMIN

    response = TestClient(main.app).patch(
        "/admin/leads/1",
        json={"name": "Updated Lead", "phone": legacy_phone},
    )

    assert response.status_code == 200
    params = engine.connection.update_statement.compile().params
    assert params["name"] == "Updated Lead"
    assert "phone" not in params
    assert "canonical_phone" not in params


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
