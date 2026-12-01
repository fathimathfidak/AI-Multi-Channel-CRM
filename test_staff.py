from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.exc import IntegrityError

import backend.auth as auth
import backend.main as main
import backend.staff as staff


BM = {
    "user_id": 20,
    "first_name": "Fathima",
    "last_name": "Manager",
    "email": "manager@example.com",
    "phone": None,
    "user_type_id": 2,
    "status": 1,
}
SALES = {
    "user_id": 22,
    "first_name": "Aisha",
    "last_name": "Agent",
    "email": "aisha@example.com",
    "phone": "+15550000001",
    "user_type_id": 3,
    "status": 1,
}
LEAD = {
    "lead_id": 101,
    "company": "Acme",
    "name": "A Lead",
    "email": "lead@example.com",
    "phone": "+14155552671",
    "canonical_phone": "+14155552671",
    "source": "Meta Ads",
    "message": None,
    "campaign_id": None,
    "location": None,
    "priority_id": 1,
    "market_source_id": 1,
    "source_name": "Meta Ads",
    "priority_name": "HOT",
    "created_at": datetime(2026, 9, 15, 10, 0),
    "updated_at": datetime(2026, 9, 15, 10, 0),
}


@pytest.fixture(autouse=True)
def configure_whatsapp_graph_version(monkeypatch):
    monkeypatch.setenv("WHATSAPP_GRAPH_API_VERSION", "v23.0")


class Result:
    def __init__(self, rows=None, row=None, scalar=None):
        self.rows = rows or []
        self.row = row
        self.scalar = scalar

    def scalar_one(self):
        return self.scalar

    def scalar_one_or_none(self):
        return self.scalar

    def first(self):
        return self.row or (self.rows[0] if self.rows else None)

    def mappings(self):
        return self

    def all(self):
        return self.rows


class StaffConnection:
    def __init__(self, allowed_sales_person=22, message_rows=None):
        self.allowed_sales_person = allowed_sales_person
        self.message_rows = message_rows
        self.followup_campaign_id = None
        self.followup_assignment_eligible = True
        self.followup_permission_allowed = True
        self.followup_opted_out = False
        self.followup_service_window = True
        self.latest_inbound = None
        self.latest_ingested_event_at = None
        self.inbound_arrived_during_attempt = False
        self.manual_phone = LEAD["phone"]
        self.manual_canonical_phone = LEAD["canonical_phone"]
        self.manual_identity_lead_ids = {101}
        self.manual_latest_inbound_at = (
            datetime.now(timezone.utc) - timedelta(minutes=5)
        )
        self.manual_service_window_open = True
        self.manual_globally_opted_out = False
        self.manual_inbound_lead_id = 101
        self.manual_inbound_verified = True
        self.manual_inbound_sender_matches = True
        self.manual_identity_sql = None
        self.followup_sequences = []
        self.followup_stages = []
        self.next_sequence_id = 900
        self.manual_attempt = None
        self.inserted_messages = []
        self.executed_statements = []
        self.executed_parameters = []
        self.existing_provider_ids = set()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement, parameters=None):
        sql = str(statement)
        self.executed_statements.append(sql)
        params = parameters or statement.compile().params
        self.executed_parameters.append(params)
        if (
            "INSERT INTO public.whatsapp_manual_send_attempts" in sql
        ):
            self.manual_attempt = {
                **params,
                "status": "processing",
                "provider_message_id": None,
                "history_recorded_at": None,
                "started_at": datetime.now(timezone.utc),
            }
            return Result()
        if (
            "SELECT attempt_id, status" in sql
            and "whatsapp_manual_send_attempts" in sql
        ):
            attempt = self.manual_attempt
            return Result(
                row=(
                    {
                        "attempt_id": attempt["attempt_id"],
                        "status": attempt["status"],
                    }
                    if attempt is not None
                    and attempt["lead_id"] == params["lead_id"]
                    and attempt["status"] in {"processing", "unknown"}
                    else None
                )
            )
        if (
            "SELECT lead_id, sales_person_id, phone_e164, message_text"
            in sql
            and "whatsapp_manual_send_attempts" in sql
        ):
            return Result(
                row=(
                    dict(self.manual_attempt)
                    if self.manual_attempt is not None
                    else None
                )
            )
        if (
            "SELECT lead_id, status, provider_message_id" in sql
            and "whatsapp_manual_send_attempts" in sql
        ):
            return Result(
                row={
                    key: self.manual_attempt[key]
                    for key in ("lead_id", "status", "provider_message_id")
                }
                if self.manual_attempt is not None
                else None
            )
        if "UPDATE public.whatsapp_manual_send_attempts" in sql:
            if "SET history_recorded_at" in sql:
                self.manual_attempt["history_recorded_at"] = datetime.now(
                    timezone.utc
                )
            elif "SET status = 'accepted'" in sql:
                provider_message_id = params["provider_message_id"]
                if provider_message_id in self.existing_provider_ids:
                    raise IntegrityError(
                        sql,
                        params,
                        Exception("duplicate provider message ID"),
                    )
                self.existing_provider_ids.add(provider_message_id)
                self.manual_attempt.update({
                    "status": "accepted",
                    "provider_message_id": provider_message_id,
                    "accepted_at": params["accepted_at"],
                    "history_recorded_at": datetime.now(timezone.utc),
                })
            elif "SET status = :status" in sql:
                self.manual_attempt.update({
                    "status": params["status"],
                    "outcome_reason": params["reason"],
                })
            return Result()
        if "SELECT campaign_id" in sql and "whatsapp_consent_campaigns" in sql:
            campaign = (
                [{"campaign_id": self.followup_campaign_id}]
                if self.followup_campaign_id is not None
                else []
            )
            return Result(rows=campaign)
        if (
            "SELECT sequence_id" in sql
            and "WHERE trigger_message_id = :trigger_message_id" in sql
        ):
            sequence = next(
                (
                    row for row in self.followup_sequences
                    if row["trigger_message_id"]
                    == params["trigger_message_id"]
                ),
                None,
            )
            return Result(row=(sequence["sequence_id"],) if sequence else None)
        if (
            "SELECT EXISTS" in sql
            and "whatsapp_manual_send_attempts" in sql
        ):
            return Result(scalar=False)
        if (
            "SELECT EXISTS" in sql
            and "whatsapp_customer_followup_sequences" in sql
            and "started_at > :accepted_at" in sql
        ):
            return Result(scalar=any(
                sequence["lead_id"] == params["lead_id"]
                and sequence["status"] == "active"
                and sequence["started_at"] > params["accepted_at"]
                for sequence in self.followup_sequences
            ))
        if (
            "SELECT EXISTS" in sql
            and "whatsapp_processed_messages" in sql
        ):
            return Result(scalar=self.inbound_arrived_during_attempt)
        if "user_row.status AS user_status" in sql:
            if not self.followup_assignment_eligible:
                return Result()
            return Result(rows=[{
                "user_id": params["sales_person_id"],
                "user_status": 1,
                "user_type_id": 3,
            }])
        if "MAX(message.provider_event_at)" in sql:
            return Result(row={
                "latest_event_at": self.latest_inbound,
                "latest_ingested_event_at": self.latest_ingested_event_at,
                "inbound_arrived_during_attempt": (
                    self.inbound_arrived_during_attempt
                ),
            })
        if "SELECT :latest_inbound >" in sql:
            return Result(scalar=self.followup_service_window)
        if "WITH active_sequences AS" in sql:
            cancelled_ids = {
                sequence["sequence_id"]
                for sequence in self.followup_sequences
                if sequence["lead_id"] == params["lead_id"]
                and sequence["status"] == "active"
            }
            for sequence in self.followup_sequences:
                if sequence["sequence_id"] in cancelled_ids:
                    sequence["status"] = "cancelled"
            for stage in self.followup_stages:
                if (
                    stage["sequence_id"] in cancelled_ids
                    and stage["status"] in {"pending", "processing"}
                ):
                    stage["status"] = "cancelled"
                    stage["reason"] = "replaced_by_new_outbound"
            return Result()
        if (
            "UPDATE public.whatsapp_customer_followup_sequences" in sql
            and "SET status = 'cancelled'" in sql
        ):
            for sequence in self.followup_sequences:
                if (
                    sequence["lead_id"] == params["lead_id"]
                    and sequence["status"] == "active"
                ):
                    sequence["status"] = "cancelled"
            return Result()
        if (
            "INSERT INTO public.whatsapp_customer_followup_sequences" in sql
        ):
            if any(
                sequence["trigger_message_id"] == params["trigger_message_id"]
                for sequence in self.followup_sequences
            ):
                return Result()
            sequence = {
                "sequence_id": self.next_sequence_id,
                "lead_id": params["lead_id"],
                "sales_person_id": params["sales_person_id"],
                "trigger_message_id": params["trigger_message_id"],
                "started_at": params["accepted_at"],
                "status": "active",
            }
            self.next_sequence_id += 1
            self.followup_sequences.append(sequence)
            return Result(rows=[{"sequence_id": sequence["sequence_id"]}])
        if (
            "UPDATE public.whatsapp_customer_followup_sequences" in sql
            and "SET status = 'active'" in sql
        ):
            sequence = next(
                (
                    row for row in self.followup_sequences
                    if row["sequence_id"] == params["sequence_id"]
                ),
                None,
            )
            if sequence is not None:
                sequence["status"] = "active"
                return Result(rows=[{"sequence_id": params["sequence_id"]}])
            return Result()
        if "INSERT INTO public.whatsapp_customer_followup_stages" in sql:
            if any(
                stage["sequence_id"] == params["sequence_id"]
                and stage["stage"] == params["stage"]
                for stage in self.followup_stages
            ):
                return Result()
            stage = {
                "sequence_id": params["sequence_id"],
                "stage": params["stage"],
                "status": "pending",
                "due_at": params["due_at"],
            }
            self.followup_stages.append(stage)
            return Result()
        if "INSERT INTO public.lead_messages" in sql:
            self.inserted_message = params
            self.inserted_messages.append(params)
            return Result()
        if "SELECT assignment.id" in sql:
            return Result(row=(12,))
        if "SELECT lead_id" in sql and "FROM public.leads" in sql:
            return Result(row=(params.get("lead_id", 101),))
        if (
            sql.strip().startswith("SELECT 1")
            and "FROM public.lead_assignments AS assignment" in sql
        ):
            if (
                params["lead_id"] == 101
                and params["sales_person_id"] == 22
            ):
                return Result(row=(1,))
            return Result()
        if "latest.provider_event_at AS latest_inbound_at" in sql:
            self.manual_identity_sql = sql
            if (
                params["lead_id"] in self.manual_identity_lead_ids
                and params["sales_person_id"] == 22
            ):
                if (
                    self.manual_inbound_lead_id != params["lead_id"]
                    or not self.manual_inbound_verified
                    or not self.manual_inbound_sender_matches
                ):
                    return Result(row={
                        "phone": self.manual_phone,
                        "canonical_phone": self.manual_canonical_phone,
                        "globally_opted_out": self.manual_globally_opted_out,
                        "latest_inbound_at": None,
                        "service_window_open": False,
                    })
                return Result(row={
                    "phone": self.manual_phone,
                    "canonical_phone": self.manual_canonical_phone,
                    "globally_opted_out": self.manual_globally_opted_out,
                    "latest_inbound_at": self.manual_latest_inbound_at,
                    "service_window_open": self.manual_service_window_open,
                })
            return Result()
        if "SELECT lead.canonical_phone" in sql:
            if params["lead_id"] == 101 and params["sales_person_id"] == 22:
                return Result(rows=[{
                    "canonical_phone": "+14155552671",
                }])
            return Result()
        if "lead_messages" in sql:
            if params["lead_id"] != 101 or params["sales_person_id"] != 22:
                return Result()
            rows = self.message_rows
            if rows is None:
                rows = [{
                    "messages": "Hello CRM",
                    "message_datetime": datetime(2026, 9, 15, 10, 0),
                }]
                rows.extend({
                    "messages": message["message"],
                    "message_datetime": message["message_datetime"],
                } for message in self.inserted_messages)
            elif not rows:
                rows = [{"messages": None, "message_datetime": None}]
            return Result(rows=rows)
        if "lead_assignments" in sql and "leads" not in sql:
            return Result(rows=[(22,)])
        if "count(" in sql.lower():
            return Result(scalar=1)
        if "lead_assignments" in sql and "leads" in sql:
            return Result(rows=[LEAD])
        if "business_manager_assignments" in sql:
            if "SELECT business_manager_assignments.id" in sql:
                person_id = next(
                    (value for key, value in params.items()
                     if "sales_person_id" in key),
                    None,
                )
                return Result(
                    row=(1,)
                    if person_id == self.allowed_sales_person
                    else None
                )
            return Result(rows=[SALES])
        if "user_type_id" in sql:
            return Result(row=(20,))
        return Result(rows=[LEAD])


class StaffEngine:
    def __init__(self, allowed_sales_person=22, message_rows=None):
        self.connection = StaffConnection(allowed_sales_person, message_rows)

    def connect(self):
        return self.connection

    def begin(self):
        return self.connection


def configure_manual_followup_send(
    monkeypatch,
    engine,
    accepted_at_values,
    *,
    message_ids=None,
    responses=None,
    campaign_id=77,
    permission_allowed=True,
    opted_out=False,
    assignment_eligible=True,
    service_window=True,
    inbound_arrived_during_attempt=False,
    before_response=None,
):
    connection = engine.connection
    connection.followup_campaign_id = campaign_id
    connection.followup_permission_allowed = permission_allowed
    connection.followup_opted_out = opted_out
    connection.followup_assignment_eligible = assignment_eligible
    connection.followup_service_window = service_window
    connection.inbound_arrived_during_attempt = (
        inbound_arrived_during_attempt
    )
    connection.latest_inbound = accepted_at_values[0] - timedelta(minutes=5)
    connection.latest_ingested_event_at = connection.latest_inbound

    class FixedDateTime:
        timestamps = iter(accepted_at_values)

        @classmethod
        def now(cls, tz=None):
            value = next(cls.timestamps)
            return value.astimezone(tz) if tz is not None else value

    monkeypatch.setattr(staff, "datetime", FixedDateTime)
    monkeypatch.setattr(staff, "engine", engine)
    monkeypatch.setenv("WHATSAPP_INITIAL_AUTO_REPLY_ENABLED", "false")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "phone-number-id")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "access-token")
    if responses is None:
        ids = iter(message_ids or ["wamid.manual-1"])
        responses = []
        for _ in accepted_at_values:
            provider_id = next(ids)

            class MetaResponse:
                ok = True

                @staticmethod
                def json(provider_id=provider_id):
                    return {"messages": [{"id": provider_id}]}

            responses.append(MetaResponse())
    pending_responses = iter(responses)
    calls = []

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        if before_response is not None:
            before_response()
        response = next(pending_responses)
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(staff.requests, "post", fake_post)
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES
    return calls


def setup_function():
    main.app.dependency_overrides.clear()


def teardown_function():
    main.app.dependency_overrides.clear()


def test_business_manager_me_returns_business_manager_role():
    main.app.dependency_overrides[staff.business_manager_user] = lambda: BM

    response = TestClient(main.app).get("/staff/business-manager/me")

    assert response.status_code == 200
    assert response.json()["user"]["user_type_id"] == 2


def test_sales_person_me_returns_sales_person_role():
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).get("/staff/sales-person/me")

    assert response.status_code == 200
    assert response.json()["user"]["user_type_id"] == 3


def test_business_manager_sees_only_assigned_sales_persons(monkeypatch):
    monkeypatch.setattr(staff, "engine", StaffEngine())
    main.app.dependency_overrides[staff.business_manager_user] = lambda: BM

    response = TestClient(main.app).get(
        "/staff/business-manager/sales-persons")

    assert response.status_code == 200
    assert [person["user_id"]
            for person in response.json()["sales_persons"]] == [22]


def test_business_manager_sales_person_search_and_status_are_scoped(monkeypatch):
    engine = StaffEngine()
    monkeypatch.setattr(staff, "engine", engine)
    main.app.dependency_overrides[staff.business_manager_user] = lambda: BM

    response = TestClient(main.app).get(
        "/staff/business-manager/sales-persons",
        params={
            "search": "555",
            "status": "active",
            "page": 1,
            "page_size": 50,
        },
    )

    assert response.status_code == 200
    assert [person["user_id"]
            for person in response.json()["sales_persons"]] == [22]
    assert response.json()["total_count"] == 1
    sql = " ".join(engine.connection.executed_statements)
    assert "business_manager_assignments.business_manager_id" in sql
    assert "business_manager_assignments.unassigned_at IS NULL" in sql
    assert "users.user_type_id" in sql
    assert "users.phone" in sql
    assert "concat_ws" in sql.lower()


def test_business_manager_cannot_view_unassigned_sales_person_by_url(
    monkeypatch,
):
    monkeypatch.setattr(staff, "engine", StaffEngine(allowed_sales_person=22))
    main.app.dependency_overrides[staff.business_manager_user] = lambda: BM

    response = TestClient(main.app).get(
        "/staff/business-manager/sales-persons/99/leads")

    assert response.status_code == 404


def test_business_manager_can_view_assigned_sales_person_leads(monkeypatch):
    engine = StaffEngine()
    monkeypatch.setattr(staff, "engine", engine)
    main.app.dependency_overrides[staff.business_manager_user] = lambda: BM

    response = TestClient(main.app).get(
        "/staff/business-manager/sales-persons/22/leads")

    assert response.status_code == 200
    assert [lead["lead_id"] for lead in response.json()["leads"]] == [101]
    lead_query = engine.connection.executed_statements[1]
    assert "leads.canonical_phone" not in lead_query


def test_sales_person_sees_only_own_assigned_leads(monkeypatch):
    engine = StaffEngine()
    monkeypatch.setattr(staff, "engine", engine)
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).get("/staff/sales-person/leads")

    assert response.status_code == 200
    assert response.json()["leads"][0]["lead_id"] == 101
    lead_query = engine.connection.executed_statements[1]
    assert "leads.canonical_phone" not in lead_query
    assert "current_lead_assignment.assigned_at DESC NULLS LAST" in lead_query
    assert "current_lead_assignment.id DESC" in lead_query
    assert "assigned_to_salesperson_id" not in lead_query
    assert "assigned_to_name" not in lead_query
    assert "assigned_to_is_active" not in lead_query


FORBIDDEN_ASSIGNED_TO_FIELDS = {
    "assigned_to_salesperson_id",
    "assigned_to_salesperson_name",
    "assigned_to_name",
    "assigned_to_is_active",
}


def assert_no_assignment_metadata(value):
    if isinstance(value, dict):
        assert not (
            set(value.keys()) & FORBIDDEN_ASSIGNED_TO_FIELDS
        )
        for nested in value.values():
            assert_no_assignment_metadata(nested)
    elif isinstance(value, list):
        for nested in value:
            assert_no_assignment_metadata(nested)


def test_sales_person_lead_json_never_exposes_assigned_to_metadata(monkeypatch):
    monkeypatch.setattr(staff, "engine", StaffEngine())
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).get("/staff/sales-person/leads")

    assert response.status_code == 200
    assert_no_assignment_metadata(response.json())


def test_sales_person_leads_combine_filters_with_active_assignment_scope(
    monkeypatch,
):
    engine = StaffEngine()
    monkeypatch.setattr(staff, "engine", engine)
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).get(
        "/staff/sales-person/leads?page=2&page_size=10&search=Jamie+Smith"
        "&market_source_id=5&priority_id=2"
        "&from_date=2026-09-01&to_date=2026-09-30"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["current_page"] == 2
    assert body["page_size"] == 10
    assert body["total_count"] == 1
    count_sql, leads_sql = engine.connection.executed_statements
    for sql in (count_sql, leads_sql):
        assert all(
            f"leads.{field}" in sql
            for field in ("name", "phone", "email", "company")
        )
        assert "leads.market_source_id" in sql
        assert "leads.priority_id" in sql
        assert "leads.created_at" in sql
        assert "lead_assignments.user_id" in sql
        assert "lead_assignments.unassigned_at IS NULL" in sql
        assert "current_lead_assignment.assigned_at DESC NULLS LAST" in sql

    count_params, lead_params = engine.connection.executed_parameters
    assert "%Jamie Smith%" in count_params.values()
    assert 5 in count_params.values()
    assert 2 in count_params.values()
    assert 22 in count_params.values()
    assert "%Jamie Smith%" in lead_params.values()
    assert 10 in lead_params.values()


def test_sales_person_lead_options_use_existing_lookups(monkeypatch):
    class OptionsConnection(StaffConnection):
        def execute(self, statement, parameters=None):
            sql = str(statement)
            if "market_sources" in sql:
                self.executed_statements.append(sql)
                return Result(rows=[{
                    "market_source_id": 5,
                    "name": "WhatsApp",
                }])
            if "priority" in sql:
                self.executed_statements.append(sql)
                return Result(rows=[{"priority_id": 2, "name": "HOT"}])
            return super().execute(statement, parameters)

    class OptionsEngine:
        def __init__(self):
            self.connection = OptionsConnection()

        def connect(self):
            return self.connection

    engine = OptionsEngine()
    monkeypatch.setattr(staff, "engine", engine)
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).get(
        "/staff/sales-person/lead-options"
    )

    assert response.status_code == 200
    assert response.json() == {
        "market_sources": [{"market_source_id": 5, "name": "WhatsApp"}],
        "priorities": [{"priority_id": 2, "name": "HOT"}],
    }


def test_sales_person_can_read_assigned_lead_messages(monkeypatch):
    monkeypatch.setattr(staff, "engine", StaffEngine())
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).get(
        "/staff/sales-person/leads/101/messages")

    assert response.status_code == 200
    assert response.json()["messages"] == [{
        "message": "Hello CRM",
        "message_datetime": "2026-09-15T10:00:00",
        "is_outgoing": False,
        "sender": "Lead",
    }]
    assert_no_assignment_metadata(response.json())


def test_sales_person_lead_related_read_responses_exclude_assignment_metadata(
    monkeypatch,
):
    monkeypatch.setattr(staff, "engine", StaffEngine())
    monkeypatch.setattr(
        staff,
        "whatsapp_embedded_signup_enabled",
        lambda: False,
    )
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES
    client = TestClient(main.app)

    responses = [
        client.get("/staff/sales-person/leads"),
        client.get("/staff/sales-person/leads/101/messages"),
        client.get(
            "/staff/sales-person/leads/101/whatsapp-conversations"
        ),
        client.get(
            "/staff/sales-person/leads/101/message-window"
        ),
    ]

    for response in responses:
        assert response.status_code == 200
        assert_no_assignment_metadata(response.json())


def test_sales_person_messages_identify_persisted_outgoing_reply(monkeypatch):
    marker = staff.OUTGOING_MESSAGE_MARKER
    monkeypatch.setattr(
        staff,
        "engine",
        StaffEngine(message_rows=[{
            "messages": f"{marker}Thanks",
            "message_datetime": datetime(2026, 9, 15, 10, 0),
        }]),
    )
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).get(
        "/staff/sales-person/leads/101/messages")

    assert response.status_code == 200
    assert response.json()["messages"] == [{
        "message": "Thanks",
        "message_datetime": "2026-09-15T10:00:00",
        "is_outgoing": True,
        "sender": "You",
    }]


def test_sales_person_assigned_lead_can_have_no_messages(monkeypatch):
    monkeypatch.setattr(staff, "engine", StaffEngine(message_rows=[]))
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).get(
        "/staff/sales-person/leads/101/messages")

    assert response.status_code == 200
    assert response.json()["messages"] == []


def test_sales_person_cannot_read_unassigned_lead_messages(monkeypatch):
    monkeypatch.setattr(staff, "engine", StaffEngine())
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).get(
        "/staff/sales-person/leads/102/messages")

    assert response.status_code == 404


def test_sales_person_cannot_read_or_reply_to_another_sales_person_lead(
    monkeypatch,
):
    engine = StaffEngine()
    monkeypatch.setattr(staff, "engine", engine)
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "phone-number-id")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "access-token")
    calls = []
    monkeypatch.setattr(
        staff.requests,
        "post",
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    other_sales_person = SALES | {"user_id": 23}
    main.app.dependency_overrides[staff.sales_person_user] = (
        lambda: other_sales_person
    )
    client = TestClient(main.app)

    messages = client.get("/staff/sales-person/leads/101/messages")
    conversations = client.get(
        "/staff/sales-person/leads/101/whatsapp-conversations"
    )
    message_window = client.get(
        "/staff/sales-person/leads/101/message-window"
    )
    reply = client.post(
        "/staff/sales-person/leads/101/messages",
        json={"message": "Unauthorized attempt"},
    )

    assert messages.status_code == 404
    assert conversations.status_code == 404
    assert message_window.status_code == 404
    assert reply.status_code == 404
    assert calls == []


def test_sales_person_reply_schedules_followups_after_acceptance(monkeypatch):
    engine = StaffEngine()
    monkeypatch.setattr(staff, "engine", engine)
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "phone-number-id")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "access-token")
    calls = []

    class MetaResponse:
        ok = True

        @staticmethod
        def json():
            return {"messages": [{"id": "wamid.manual-1="}]}

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return MetaResponse()

    monkeypatch.setattr(staff.requests, "post", fake_post)
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).post(
        "/staff/sales-person/leads/101/messages",
        json={"message": "Thanks for reaching out"},
    )

    assert response.status_code == 200
    assert response.json()["message"] == "Thanks for reaching out"
    assert response.json()["is_outgoing"] is True
    assert calls[0][0].endswith("/phone-number-id/messages")
    assert calls[0][1]["headers"]["Authorization"] == "Bearer access-token"
    assert calls[0][1]["json"]["to"] == "14155552671"
    assert calls[0][1]["json"]["text"]["body"] == "Thanks for reaching out"
    assert engine.connection.inserted_message["message"].endswith(
        "Thanks for reaching out")
    assert engine.connection.inserted_message["lead_id"] == 101
    assert engine.connection.inserted_message["sales_person_id"] == 22
    assert engine.connection.inserted_message["message_datetime"] is not None
    assert engine.connection.manual_attempt["status"] == "accepted"
    assert engine.connection.manual_attempt["message_type"] == "text"
    assert engine.connection.manual_attempt["template_name"] is None
    assert engine.connection.manual_attempt["template_language"] is None
    assert engine.connection.manual_attempt["template_components"] is None
    assert engine.connection.manual_attempt["provider_message_id"] == (
        "wamid.manual-1="
    )
    assert response.json()["follow_up_scheduled"] is True
    assert not hasattr(engine.connection, "inserted_sequence")
    assert not hasattr(engine.connection, "inserted_stage")

    conversation = TestClient(main.app).get(
        "/staff/sales-person/leads/101/messages",
    )
    assert conversation.status_code == 200
    assert conversation.json()["messages"] == [
        {
            "message": "Hello CRM",
            "message_datetime": "2026-09-15T10:00:00",
            "is_outgoing": False,
            "sender": "Lead",
        },
        {
            "message": "Thanks for reaching out",
            "message_datetime": response.json()["message_datetime"],
            "is_outgoing": True,
            "sender": "You",
        },
    ]


def test_manual_message_requires_latest_verified_inbound_inside_window(
    monkeypatch,
):
    engine = StaffEngine()
    monkeypatch.setattr(staff, "engine", engine)
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "phone-number-id")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "access-token")
    calls = []

    class MetaResponse:
        ok = True

        @staticmethod
        def json():
            return {"messages": [{"id": "wamid.manual-window-test"}]}

    monkeypatch.setattr(
        staff.requests,
        "post",
        lambda *args, **kwargs: (
            calls.append((args, kwargs)) or MetaResponse()
        ),
    )
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).post(
        "/staff/sales-person/leads/101/messages",
        json={"message": "Thanks for reaching out"},
    )

    assert response.status_code == 200
    assert len(calls) == 1
    assert "message.signature_verified IS TRUE" in (
        engine.connection.manual_identity_sql
    )
    assert "COALESCE(lead.canonical_phone, lead.phone)" in (
        engine.connection.manual_identity_sql
    )
    assert "regexp_replace(" in engine.connection.manual_identity_sql
    assert "whatsapp_consent_global_opt_outs AS opt_out" in (
        engine.connection.manual_identity_sql
    )
    assert "INTERVAL '24 hours'" in engine.connection.manual_identity_sql


def test_manual_message_matches_verified_inbound_to_formatted_legacy_phone(
    monkeypatch,
):
    engine = StaffEngine()
    engine.connection.manual_phone = "+1 (415) 555-2671"
    engine.connection.manual_canonical_phone = None
    calls = configure_manual_followup_send(
        monkeypatch,
        engine,
        [datetime.now(timezone.utc)],
    )
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).post(
        "/staff/sales-person/leads/101/messages",
        json={"message": "Thanks for reaching out"},
    )

    assert response.status_code == 200
    assert calls[0][1]["json"]["to"] == "14155552671"
    assert "COALESCE(lead.canonical_phone, lead.phone)" in (
        engine.connection.manual_identity_sql
    )
    assert engine.connection.inserted_message["lead_id"] == 101
    assert engine.connection.manual_attempt["recipient_phone"] == "14155552671"


def test_manual_message_blocks_global_whatsapp_opt_out(monkeypatch):
    engine = StaffEngine()
    engine.connection.manual_globally_opted_out = True
    monkeypatch.setattr(staff, "engine", engine)
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "phone-number-id")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "access-token")
    calls = []
    monkeypatch.setattr(
        staff.requests,
        "post",
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).post(
        "/staff/sales-person/leads/101/messages",
        json={"message": "Thanks for reaching out"},
    )

    assert response.status_code == 409
    assert "opted out" in response.json()["detail"]
    assert calls == []
    assert engine.connection.manual_attempt is None


@pytest.mark.parametrize("lead_id", [101, 105])
def test_manual_reply_accepts_verified_recent_inbound_for_multiple_leads(
    monkeypatch, lead_id
):
    engine = StaffEngine()
    engine.connection.manual_identity_lead_ids.add(lead_id)
    engine.connection.manual_inbound_lead_id = lead_id
    calls = configure_manual_followup_send(
        monkeypatch,
        engine,
        [datetime.now(timezone.utc)],
    )

    response = TestClient(main.app).post(
        f"/staff/sales-person/leads/{lead_id}/messages",
        json={"message": "Thanks for reaching out"},
    )

    assert response.status_code == 200
    assert len(calls) == 1
    assert engine.connection.manual_attempt["lead_id"] == lead_id
    assert engine.connection.inserted_message["lead_id"] == lead_id
    assert "message.signature_verified IS TRUE" in (
        engine.connection.manual_identity_sql
    )
    assert "message.lead_id = lead.lead_id" in (
        engine.connection.manual_identity_sql
    )


def test_manual_message_sends_to_raw_phone_when_identity_is_unreviewed(
    monkeypatch,
):
    engine = StaffEngine()
    raw_phone = "15550000001"
    engine.connection.manual_phone = raw_phone
    engine.connection.manual_canonical_phone = None
    accepted_at = datetime(2026, 11, 1, 19, 40, tzinfo=timezone.utc)
    calls = configure_manual_followup_send(
        monkeypatch,
        engine,
        [accepted_at],
    )

    response = TestClient(main.app).post(
        "/staff/sales-person/leads/101/messages",
        json={"message": "Thanks for reaching out"},
    )

    assert response.status_code == 200
    assert calls[0][1]["json"]["to"] == raw_phone
    assert engine.connection.manual_attempt["phone_e164"] is None
    assert engine.connection.manual_attempt["recipient_phone"] == raw_phone
    assert "COALESCE(lead.canonical_phone, lead.phone)" in (
        engine.connection.manual_identity_sql
    )


@pytest.mark.parametrize(
    (
        "latest_inbound_at",
        "service_window_open",
        "canonical_phone",
        "expected_status",
        "detail",
    ),
    [
        (
            datetime.now(timezone.utc) - timedelta(hours=25),
            False,
            LEAD["canonical_phone"],
            409,
            "24-hour customer service window",
        ),
        (
            datetime.now(timezone.utc) + timedelta(minutes=1),
            False,
            LEAD["canonical_phone"],
            409,
            "24-hour customer service window",
        ),
        (
            None,
            False,
            LEAD["canonical_phone"],
            409,
            "verified customer message is required",
        ),
        (
            datetime.now(timezone.utc) - timedelta(minutes=5),
            True,
            None,
            422,
            "valid WhatsApp phone number",
        ),
        (
            datetime.now(timezone.utc) - timedelta(minutes=5),
            True,
            "+1415555267",
            422,
            "canonical phone identity is invalid",
        ),
    ],
)
def test_manual_message_rejects_outside_window_missing_timestamp_or_identity(
    monkeypatch,
    latest_inbound_at,
    service_window_open,
    canonical_phone,
    expected_status,
    detail,
):
    engine = StaffEngine()
    engine.connection.manual_latest_inbound_at = latest_inbound_at
    engine.connection.manual_service_window_open = service_window_open
    engine.connection.manual_canonical_phone = canonical_phone
    if canonical_phone is None:
        engine.connection.manual_phone = ""
    monkeypatch.setattr(staff, "engine", engine)
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "phone-number-id")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "access-token")
    calls = []
    monkeypatch.setattr(
        staff.requests,
        "post",
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).post(
        "/staff/sales-person/leads/101/messages",
        json={"message": "Thanks for reaching out"},
    )

    assert response.status_code == expected_status
    assert detail in response.json()["detail"]
    assert calls == []


@pytest.mark.parametrize(
    ("inbound_lead_id", "verified", "sender_matches"),
    [
        (102, True, True),
        (101, False, True),
        (101, True, False),
    ],
)
def test_manual_message_rejects_incorrectly_associated_or_unverified_inbound(
    monkeypatch,
    inbound_lead_id,
    verified,
    sender_matches,
):
    engine = StaffEngine()
    engine.connection.manual_inbound_lead_id = inbound_lead_id
    engine.connection.manual_inbound_verified = verified
    engine.connection.manual_inbound_sender_matches = sender_matches
    monkeypatch.setattr(staff, "engine", engine)
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "phone-number-id")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "access-token")
    calls = []
    monkeypatch.setattr(
        staff.requests,
        "post",
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).post(
        "/staff/sales-person/leads/101/messages",
        json={"message": "Thanks for reaching out"},
    )

    assert response.status_code == 409
    assert "verified customer message is required" in response.json()["detail"]
    assert calls == []
    assert "message.lead_id = lead.lead_id" in (
        engine.connection.manual_identity_sql
    )
    assert "message.signature_verified IS TRUE" in (
        engine.connection.manual_identity_sql
    )


def test_confirmed_manual_message_schedules_two_followup_stages(
    monkeypatch,
):
    engine = StaffEngine()
    accepted_at = datetime(2026, 11, 1, 19, 40, tzinfo=timezone.utc)
    connection = engine.connection
    connection.latest_inbound = accepted_at - timedelta(minutes=5)
    calls = configure_manual_followup_send(
        monkeypatch, engine, [accepted_at]
    )

    response = TestClient(main.app).post(
        "/staff/sales-person/leads/101/messages",
        json={"message": "Thanks for reaching out"},
    )

    assert response.status_code == 200
    assert response.json()["follow_up_scheduled"] is True
    assert response.json()["message"] == "Thanks for reaching out"
    assert calls[0][1]["json"]["text"]["body"] == "Thanks for reaching out"
    assert connection.inserted_message["message"].endswith(
        "Thanks for reaching out"
    )
    assert len(connection.followup_sequences) == 1
    assert connection.followup_sequences[0]["status"] == "active"
    assert connection.followup_sequences[0]["trigger_message_id"] == (
        "wamid.manual-1"
    )
    assert [
        stage["due_at"] for stage in connection.followup_stages
    ] == [
        accepted_at + timedelta(hours=24),
        accepted_at + timedelta(hours=48),
    ]


def test_second_manual_message_replaces_sequence_from_its_acceptance_time(
    monkeypatch,
):
    engine = StaffEngine()
    connection = engine.connection
    first_accepted_at = datetime(2026, 11, 1, 19, 40, tzinfo=timezone.utc)
    second_accepted_at = first_accepted_at + timedelta(minutes=3)
    connection.latest_inbound = first_accepted_at - timedelta(minutes=5)
    calls = configure_manual_followup_send(
        monkeypatch,
        engine,
        [first_accepted_at, second_accepted_at],
        message_ids=["wamid.manual-1", "wamid.manual-2"],
    )
    client = TestClient(main.app)

    first = client.post(
        "/staff/sales-person/leads/101/messages",
        json={"message": "First manual reply"},
    )
    second = client.post(
        "/staff/sales-person/leads/101/messages",
        json={"message": "Second manual reply"},
    )

    assert first.status_code == second.status_code == 200
    assert len(calls) == 2
    assert first.json()["follow_up_scheduled"] is True
    assert second.json()["follow_up_scheduled"] is True
    assert [sequence["status"] for sequence in connection.followup_sequences] == [
        "cancelled",
        "active",
    ]
    assert [
        (stage["status"], stage.get("reason"))
        for stage in connection.followup_stages
    ] == [
        ("cancelled", "replaced_by_new_outbound"),
        ("cancelled", "replaced_by_new_outbound"),
        ("pending", None),
        ("pending", None),
    ]


def test_confirmed_manual_message_replaces_existing_sequence(
    monkeypatch,
):
    engine = StaffEngine()
    connection = engine.connection
    accepted_at = datetime(2026, 11, 1, 19, 40, tzinfo=timezone.utc)
    connection.followup_sequences.append({
        "sequence_id": 50,
        "lead_id": 101,
        "started_at": accepted_at - timedelta(minutes=10),
        "trigger_message_id": "wamid.existing",
        "status": "active",
    })
    connection.followup_stages.extend([
        {"sequence_id": 50, "stage": stage, "status": "pending"}
        for stage in (1, 2)
    ])
    configure_manual_followup_send(monkeypatch, engine, [accepted_at])
    monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", "false")

    response = TestClient(main.app).post(
        "/staff/sales-person/leads/101/messages",
        json={"message": "Manual reply"},
    )

    assert response.status_code == 200
    assert response.json()["follow_up_scheduled"] is True
    assert [sequence["status"] for sequence in connection.followup_sequences] == [
        "cancelled",
        "active",
    ]
    assert [stage["status"] for stage in connection.followup_stages] == [
        "cancelled",
        "cancelled",
        "pending",
        "pending",
    ]


@pytest.mark.parametrize(
    "outcome",
    ["rejected", "server_error", "exceptional", "uncertain"],
)
def test_unsuccessful_or_uncertain_manual_send_preserves_sequence(
    monkeypatch, outcome
):
    engine = StaffEngine()
    connection = engine.connection
    accepted_at = datetime(2026, 11, 1, 19, 40, tzinfo=timezone.utc)
    connection.latest_inbound = accepted_at - timedelta(minutes=5)
    connection.followup_sequences.append({
        "sequence_id": 50,
        "lead_id": 101,
        "started_at": accepted_at - timedelta(minutes=10),
        "trigger_message_id": "wamid.existing",
        "status": "active",
    })
    connection.followup_stages.extend([
        {
            "sequence_id": 50,
            "stage": stage,
            "status": "pending",
            "due_at": accepted_at + timedelta(minutes=stage * 5),
        }
        for stage in (1, 2)
    ])
    if outcome == "rejected":
        response = SimpleNamespace(
            ok=False,
            status_code=400,
            json=lambda: {"error": {"message": "rejected"}},
        )
    elif outcome == "server_error":
        response = SimpleNamespace(
            ok=False,
            status_code=500,
            json=lambda: {"error": {"message": "server error"}},
        )
    elif outcome == "exceptional":
        response = staff.requests.RequestException("connection failed")
    else:
        response = SimpleNamespace(
            ok=True,
            json=lambda: {"messages": [{}]},
        )
    configure_manual_followup_send(
        monkeypatch,
        engine,
        [accepted_at],
        responses=[response],
    )

    result = TestClient(main.app).post(
        "/staff/sales-person/leads/101/messages",
        json={"message": "Manual reply"},
    )

    assert result.status_code == 502
    if outcome in {"exceptional", "server_error", "uncertain"}:
        assert "outcome is unknown" in result.json()["detail"]
        assert "do not retry" in result.json()["detail"]
    assert len(connection.followup_sequences) == 1
    assert connection.followup_sequences[0]["status"] == "active"
    assert [stage["status"] for stage in connection.followup_stages] == [
        "pending",
        "pending",
    ]
    if outcome != "exceptional":
        assert result.json().get("follow_up_scheduled") is not True


def test_admin_reconciliation_records_late_manual_acceptance_idempotently(
    monkeypatch,
):
    engine = StaffEngine()
    connection = engine.connection
    attempt_id = "123e4567-e89b-12d3-a456-426614174000"
    accepted_at = datetime.now(timezone.utc) - timedelta(minutes=2)
    provider_id = "wamid.manual-reconciled-unit-test="
    connection.manual_attempt = {
        "attempt_id": attempt_id,
        "lead_id": 101,
        "sales_person_id": 22,
        "phone_e164": LEAD["canonical_phone"],
        "message_text": "Confirmed late manual message",
        "status": "unknown",
        "provider_message_id": None,
        "history_recorded_at": None,
    }
    connection.followup_sequences.append({
        "sequence_id": 700,
        "lead_id": 101,
        "started_at": accepted_at + timedelta(seconds=10),
        "trigger_message_id": "wamid.newer-salesperson-message",
        "status": "active",
    })
    connection.followup_stages.extend([
        {"sequence_id": 700, "stage": stage, "status": "pending"}
        for stage in (1, 2)
    ])
    monkeypatch.setattr(staff, "engine", engine)
    monkeypatch.setenv("WHATSAPP_INITIAL_AUTO_REPLY_ENABLED", "false")
    monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", "false")
    monkeypatch.setitem(
        main.app.dependency_overrides,
        staff.admin_user,
        lambda: {"user_id": 1, "user_type_id": 1, "status": 1},
    )
    client = TestClient(main.app)
    payload = {
        "outcome": "accepted",
        "evidence_reference": "meta-export/manual-attempt-42",
        "provider_message_id": provider_id,
        "accepted_at": accepted_at.isoformat(),
    }

    response = client.post(
        f"/admin/whatsapp/manual-send-attempts/{attempt_id}/reconcile",
        json=payload,
    )
    duplicate = client.post(
        f"/admin/whatsapp/manual-send-attempts/{attempt_id}/reconcile",
        json=payload,
    )

    assert response.status_code == duplicate.status_code == 200
    assert response.json() == {
        "attempt_id": attempt_id,
        "status": "accepted",
        "follow_up_scheduled": False,
    }
    assert duplicate.json() == response.json()
    assert connection.manual_attempt["status"] == "accepted"
    assert connection.manual_attempt["provider_message_id"] == provider_id
    assert connection.manual_attempt["history_recorded_at"] is not None
    assert len(connection.inserted_messages) == 1
    assert connection.inserted_message["lead_id"] == 101
    assert connection.inserted_message["sales_person_id"] == 22
    assert connection.followup_sequences[0]["status"] == "active"
    assert [stage["status"] for stage in connection.followup_stages] == [
        "pending",
        "pending",
    ]


def test_late_manual_acceptance_creates_a_followup_sequence(
    monkeypatch,
):
    engine = StaffEngine()
    connection = engine.connection
    attempt_id = "123e4567-e89b-12d3-a456-426614174001"
    accepted_at = datetime.now(timezone.utc) - timedelta(minutes=2)
    provider_id = "wamid.late-acceptance-no-sequence"
    configure_manual_followup_send(monkeypatch, engine, [accepted_at])
    connection.manual_attempt = {
        "attempt_id": attempt_id,
        "lead_id": 101,
        "sales_person_id": 22,
        "phone_e164": LEAD["canonical_phone"],
        "message_text": "Confirmed late manual message",
        "status": "unknown",
        "provider_message_id": None,
        "history_recorded_at": None,
        "started_at": accepted_at - timedelta(seconds=10),
    }
    monkeypatch.setitem(
        main.app.dependency_overrides,
        staff.admin_user,
        lambda: {"user_id": 1, "user_type_id": 1, "status": 1},
    )

    response = TestClient(main.app).post(
        f"/admin/whatsapp/manual-send-attempts/{attempt_id}/reconcile",
        json={
            "outcome": "accepted",
            "evidence_reference": "meta-export/late-acceptance-43",
            "provider_message_id": provider_id,
            "accepted_at": accepted_at.isoformat(),
        },
    )

    assert response.status_code == 200
    assert response.json()["follow_up_scheduled"] is True
    assert connection.manual_attempt["status"] == "accepted"
    assert connection.manual_attempt["provider_message_id"] == provider_id
    assert len(connection.inserted_messages) == 1
    assert len(connection.followup_sequences) == 1
    assert connection.followup_sequences[0]["trigger_message_id"] == provider_id
    assert [stage["due_at"] for stage in connection.followup_stages] == [
        accepted_at + timedelta(hours=24),
        accepted_at + timedelta(hours=48),
    ]


def test_uncertain_send_reconciliation_schedules_once(monkeypatch):
    engine = StaffEngine()
    accepted_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    response = SimpleNamespace(ok=True, json=lambda: {"messages": [{}]})
    configure_manual_followup_send(
        monkeypatch,
        engine,
        [accepted_at],
        responses=[response],
    )
    client = TestClient(main.app)

    uncertain = client.post(
        "/staff/sales-person/leads/101/messages",
        json={"message": "Delivery confirmation pending"},
    )
    connection = engine.connection
    attempt_id = connection.manual_attempt["attempt_id"]
    assert uncertain.status_code == 502
    assert connection.manual_attempt["status"] == "unknown"
    assert connection.followup_sequences == []
    assert connection.followup_stages == []

    monkeypatch.setattr(staff, "datetime", datetime)
    monkeypatch.setitem(
        main.app.dependency_overrides,
        staff.admin_user,
        lambda: {"user_id": 1, "user_type_id": 1, "status": 1},
    )
    reconciliation = {
        "outcome": "accepted",
        "evidence_reference": "meta-export/uncertain-attempt-1",
        "provider_message_id": "wamid.uncertain-reconciled-1",
        "accepted_at": accepted_at.isoformat(),
    }
    reconciled = client.post(
        f"/admin/whatsapp/manual-send-attempts/{attempt_id}/reconcile",
        json=reconciliation,
    )
    duplicate = client.post(
        f"/admin/whatsapp/manual-send-attempts/{attempt_id}/reconcile",
        json=reconciliation,
    )

    assert reconciled.status_code == duplicate.status_code == 200
    assert reconciled.json()["follow_up_scheduled"] is True
    assert duplicate.json()["follow_up_scheduled"] is False
    assert len(connection.followup_sequences) == 1
    assert len(connection.followup_stages) == 2
    assert connection.followup_sequences[0]["trigger_message_id"] == (
        "wamid.uncertain-reconciled-1"
    )


@pytest.mark.parametrize(
    "gate",
    [
        "inactive_campaign",
        "unverified_consent",
        "opted_out",
        "assignment",
        "service_window",
        "inbound_during_attempt",
    ],
)
def test_confirmed_manual_message_schedules_independent_of_future_send_gates(
    monkeypatch, gate
):
    engine = StaffEngine()
    connection = engine.connection
    accepted_at = datetime(2026, 11, 1, 19, 40, tzinfo=timezone.utc)
    connection.latest_inbound = accepted_at - timedelta(minutes=5)
    connection.followup_sequences.append({
        "sequence_id": 50,
        "lead_id": 101,
        "started_at": accepted_at - timedelta(minutes=10),
        "trigger_message_id": "wamid.existing",
        "status": "active",
    })
    connection.followup_stages.extend([
        {"sequence_id": 50, "stage": 1, "status": "pending"},
        {"sequence_id": 50, "stage": 2, "status": "pending"},
    ])
    configure_manual_followup_send(
        monkeypatch,
        engine,
        [accepted_at],
        campaign_id=None if gate == "inactive_campaign" else 77,
        permission_allowed=gate != "unverified_consent",
        opted_out=gate == "opted_out",
        assignment_eligible=gate != "assignment",
        service_window=gate != "service_window",
        inbound_arrived_during_attempt=gate == "inbound_during_attempt",
    )

    response = TestClient(main.app).post(
        "/staff/sales-person/leads/101/messages",
        json={"message": "Manual reply"},
    )

    assert response.status_code == 200
    assert connection.inserted_message["message"].endswith("Manual reply")
    should_schedule = gate != "inbound_during_attempt"
    assert response.json()["follow_up_scheduled"] is should_schedule
    if should_schedule:
        assert [sequence["status"] for sequence in connection.followup_sequences] == [
            "cancelled",
            "active",
        ]
        assert [stage["status"] for stage in connection.followup_stages] == [
            "cancelled",
            "cancelled",
            "pending",
            "pending",
        ]
    else:
        assert len(connection.followup_sequences) == 1
        assert connection.followup_sequences[0]["status"] == "active"
        assert [stage["status"] for stage in connection.followup_stages] == [
            "pending",
            "pending",
        ]


def test_missing_inbound_timestamp_does_not_block_manual_followup_scheduling(
    monkeypatch,
):
    engine = StaffEngine()
    accepted_at = datetime(2026, 11, 1, 19, 40, tzinfo=timezone.utc)
    connection = engine.connection
    configure_manual_followup_send(monkeypatch, engine, [accepted_at])
    connection.latest_ingested_event_at = None

    response = TestClient(main.app).post(
        "/staff/sales-person/leads/101/messages",
        json={"message": "Manual reply"},
    )

    assert response.status_code == 200
    assert response.json()["follow_up_scheduled"] is True
    assert len(connection.followup_sequences) == 1
    assert len(connection.followup_stages) == 2


def test_customer_reply_during_manual_send_prevents_followup_scheduling(
    monkeypatch,
):
    engine = StaffEngine()
    accepted_at = datetime(2026, 11, 1, 19, 40, tzinfo=timezone.utc)
    connection = engine.connection

    def record_inbound_reply():
        connection.inbound_arrived_during_attempt = True

    configure_manual_followup_send(
        monkeypatch,
        engine,
        [accepted_at],
        before_response=record_inbound_reply,
    )

    response = TestClient(main.app).post(
        "/staff/sales-person/leads/101/messages",
        json={"message": "Manual reply"},
    )

    assert response.status_code == 200
    assert response.json()["follow_up_scheduled"] is False
    assert connection.inserted_message["message"].endswith("Manual reply")
    assert connection.followup_sequences == []
    assert connection.followup_stages == []


def test_consent_token_is_sent_manually_but_not_persisted(monkeypatch):
    engine = StaffEngine()
    monkeypatch.setattr(staff, "engine", engine)
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "phone-number-id")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "access-token")
    token = "A" * 43
    message = (
        "Please review: "
        f"https://crm.example/whatsapp-consent#token={token}"
    )
    calls = []

    class MetaResponse:
        ok = True

        @staticmethod
        def json():
            return {"messages": [{"id": "wamid.manual-consent-link"}]}

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return MetaResponse()

    monkeypatch.setattr(staff.requests, "post", fake_post)
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).post(
        "/staff/sales-person/leads/101/messages",
        json={"message": message},
    )

    persisted = engine.connection.inserted_message["message"]
    assert response.status_code == 200
    assert response.json()["message"].endswith("#token=[redacted]")
    assert token not in persisted
    assert token not in response.text
    assert calls[0][1]["json"]["text"]["body"] == message


def test_sales_person_template_send_works_outside_window_and_is_audited(
    monkeypatch,
):
    engine = StaffEngine()
    engine.connection.manual_service_window_open = False
    monkeypatch.setattr(staff, "engine", engine)
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "phone-number-id")
    monkeypatch.setenv("WHATSAPP_BUSINESS_ACCOUNT_ID", "business-account-id")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "unit-test-token")
    template = {
        "name": "appointment_notice",
        "language": "en_US",
        "status": "APPROVED",
        "category": "UTILITY",
        "components": [
            {"type": "BODY", "text": "Hi {{1}}, your appointment is {{2}}."}
        ],
    }
    calls = []

    class TemplateResponse:
        ok = True

        @staticmethod
        def json():
            return {"data": [template]}

    class SendResponse:
        ok = True

        @staticmethod
        def json():
            return {"messages": [{"id": "wamid.approved-template-1"}]}

    def fake_get(url, **kwargs):
        calls.append(("get", url, kwargs))
        return TemplateResponse()

    def fake_post(url, **kwargs):
        calls.append(("post", url, kwargs))
        return SendResponse()

    monkeypatch.setattr(staff.requests, "get", fake_get)
    monkeypatch.setattr(staff.requests, "post", fake_post)
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).post(
        "/staff/sales-person/leads/101/messages/template",
        json={
            "template_name": "appointment_notice",
            "template_language": "en_US",
            "components": [
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "text": "Aisha"},
                        {"type": "text", "text": "tomorrow"},
                    ],
                }
            ],
        },
    )

    assert response.status_code == 200
    assert response.json()["message"] == (
        "WhatsApp template: appointment_notice (en_US)"
    )
    assert engine.connection.manual_attempt["message_type"] == "template"
    assert engine.connection.manual_attempt["template_name"] == (
        "appointment_notice"
    )
    assert engine.connection.manual_attempt["template_language"] == "en_US"
    assert json.loads(
        engine.connection.manual_attempt["template_components"]
    ) == [{
        "type": "body",
        "parameters": [
            {"type": "text", "text": "Aisha"},
            {"type": "text", "text": "tomorrow"},
        ],
    }]
    assert engine.connection.manual_attempt["status"] == "accepted"
    sent_payload = next(call[2]["json"] for call in calls if call[0] == "post")
    assert sent_payload["type"] == "template"
    assert sent_payload["template"]["name"] == "appointment_notice"
    assert sent_payload["template"]["language"] == {"code": "en_US"}
    assert sent_payload["template"]["components"][0]["parameters"][1] == {
        "type": "text",
        "text": "tomorrow",
    }
    assert engine.connection.inserted_message["message"].endswith(
        "WhatsApp template: appointment_notice (en_US)"
    )


def test_sales_person_template_catalog_returns_only_approved_templates(
    monkeypatch,
):
    engine = StaffEngine()
    monkeypatch.setattr(staff, "engine", engine)
    monkeypatch.setenv("WHATSAPP_BUSINESS_ACCOUNT_ID", "business-account-id")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "unit-test-token")
    monkeypatch.setitem(
        main.app.dependency_overrides,
        staff.sales_person_user,
        lambda: SALES,
    )

    class TemplateResponse:
        ok = True

        @staticmethod
        def json():
            return {
                "data": [
                    {
                        "name": "approved_one",
                        "language": "en",
                        "status": "APPROVED",
                        "components": [],
                    },
                    {
                        "name": "pending_one",
                        "language": "en",
                        "status": "PENDING",
                        "components": [],
                    },
                ]
            }

    monkeypatch.setattr(
        staff.requests,
        "get",
        lambda *_args, **_kwargs: TemplateResponse(),
    )

    response = TestClient(main.app).get(
        "/staff/sales-person/leads/101/whatsapp-templates"
    )

    assert response.status_code == 200
    assert [item["name"] for item in response.json()["templates"]] == [
        "approved_one"
    ]


def test_missing_meta_template_permission_fails_safely(monkeypatch):
    engine = StaffEngine()
    monkeypatch.setattr(staff, "engine", engine)
    monkeypatch.setenv("WHATSAPP_BUSINESS_ACCOUNT_ID", "business-account-id")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "unit-test-token")
    monkeypatch.setitem(
        main.app.dependency_overrides,
        staff.sales_person_user,
        lambda: SALES,
    )

    class ForbiddenResponse:
        ok = False
        status_code = 403

    monkeypatch.setattr(
        staff.requests,
        "get",
        lambda *_args, **_kwargs: ForbiddenResponse(),
    )

    response = TestClient(main.app).get(
        "/staff/sales-person/leads/101/whatsapp-templates"
    )

    assert response.status_code == 503
    assert "permissions" in response.json()["detail"]
    assert "unit-test-token" not in response.text
    assert engine.connection.manual_attempt is None


def test_text_send_requires_explicit_whatsapp_graph_version(monkeypatch):
    engine = StaffEngine()
    monkeypatch.setattr(staff, "engine", engine)
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "phone-number-id")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "unit-test-token")
    monkeypatch.delenv("WHATSAPP_GRAPH_API_VERSION")
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).post(
        "/staff/sales-person/leads/101/messages",
        json={"message": "A normal text reply"},
    )

    assert response.status_code == 503
    assert "Graph API version" in response.json()["detail"]
    assert engine.connection.manual_attempt is None


def test_sales_person_reply_without_provider_id_is_durably_unknown(
    monkeypatch,
):
    engine = StaffEngine()
    monkeypatch.setattr(staff, "engine", engine)
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "phone-number-id")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "access-token")

    class UnconfirmedMetaResponse:
        ok = True

        @staticmethod
        def json():
            return {"messages": [{}]}

    monkeypatch.setattr(
        staff.requests, "post", lambda *_args, **_kwargs: UnconfirmedMetaResponse()
    )
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).post(
        "/staff/sales-person/leads/101/messages",
        json={"message": "Thanks for reaching out"},
    )

    assert response.status_code == 502
    assert "do not retry" in response.json()["detail"]
    assert engine.connection.manual_attempt["status"] == "unknown"
    assert engine.connection.manual_attempt["outcome_reason"] == (
        "whatsapp_acceptance_unconfirmed"
    )
    assert not hasattr(engine.connection, "inserted_message")
    assert not hasattr(engine.connection, "inserted_sequence")


def test_sales_person_reply_preserves_unique_provider_id_constraint(
    monkeypatch,
):
    engine = StaffEngine()
    duplicate_id = "wamid.already-used="
    engine.connection.existing_provider_ids.add(duplicate_id)
    accepted_at = datetime.now(timezone.utc)
    configure_manual_followup_send(
        monkeypatch,
        engine,
        [accepted_at],
        responses=[
            SimpleNamespace(
                ok=True,
                json=lambda: {"messages": [{"id": duplicate_id}]},
            )
        ],
    )

    response = TestClient(main.app).post(
        "/staff/sales-person/leads/101/messages",
        json={"message": "Thanks for reaching out"},
    )

    assert response.status_code == 502
    assert "do not retry" in response.json()["detail"]
    assert engine.connection.manual_attempt["status"] == "unknown"
    assert engine.connection.manual_attempt["provider_message_id"] is None
    assert not hasattr(engine.connection, "inserted_message")
    assert engine.connection.existing_provider_ids == {duplicate_id}


@pytest.mark.parametrize("status", ["processing", "unknown"])
def test_sales_person_reply_blocks_while_prior_attempt_is_unresolved(
    monkeypatch, status
):
    engine = StaffEngine()
    attempt_id = "123e4567-e89b-12d3-a456-426614174002"
    engine.connection.manual_attempt = {
        "attempt_id": attempt_id,
        "lead_id": 101,
        "status": status,
    }
    monkeypatch.setattr(staff, "engine", engine)
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "phone-number-id")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "access-token")
    provider_calls = []
    monkeypatch.setattr(
        staff.requests,
        "post",
        lambda *args, **kwargs: provider_calls.append((args, kwargs)),
    )
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).post(
        "/staff/sales-person/leads/101/messages",
        json={"message": "A later reply"},
    )

    assert response.status_code == 409
    assert attempt_id in response.json()["detail"]
    assert "reconcile" in response.json()["detail"]
    assert provider_calls == []
    assert engine.connection.manual_attempt["status"] == status


def test_followup_config_does_not_affect_manual_messaging(monkeypatch):
    engine = StaffEngine()
    monkeypatch.setattr(staff, "engine", engine)
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "phone-number-id")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "access-token")
    monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", "true")

    class MetaResponse:
        ok = True

        @staticmethod
        def json():
            return {"messages": [{"id": "wamid.manual-1"}]}

    monkeypatch.setattr(
        staff.requests, "post", lambda *_args, **_kwargs: MetaResponse()
    )
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).post(
        "/staff/sales-person/leads/101/messages",
        json={"message": "Thanks for reaching out"},
    )

    assert response.status_code == 200
    assert response.json()["follow_up_scheduled"] is True
    assert engine.connection.inserted_message["message"].endswith(
        "Thanks for reaching out"
    )
    assert not hasattr(engine.connection, "inserted_sequence")


def test_sales_person_reply_requires_assigned_lead(monkeypatch):
    engine = StaffEngine()
    monkeypatch.setattr(staff, "engine", engine)
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "phone-number-id")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "access-token")
    main.app.dependency_overrides[staff.sales_person_user] = lambda: SALES

    response = TestClient(main.app).post(
        "/staff/sales-person/leads/102/messages",
        json={"message": "Hello"},
    )

    assert response.status_code == 404
    assert not hasattr(engine.connection, "inserted_message")


def test_roles_cannot_cross_access_staff_endpoints():
    main.app.dependency_overrides[auth.current_user] = lambda: BM
    client = TestClient(main.app)

    assert client.get("/staff/sales-person/leads").status_code == 403
    assert client.get(
        "/staff/sales-person/lead-options"
    ).status_code == 403
    main.app.dependency_overrides[auth.current_user] = lambda: SALES
    assert client.get(
        "/staff/business-manager/sales-persons").status_code == 403


def test_staff_role_dependencies_reject_admin():
    main.app.dependency_overrides[auth.current_user] = lambda: {
        "user_id": 1, "user_type_id": 1, "status": 1,
    }
    client = TestClient(main.app)

    assert client.get("/staff/sales-person/leads").status_code == 403
    assert client.get(
        "/staff/sales-person/lead-options"
    ).status_code == 403
    assert client.get(
        "/staff/business-manager/sales-persons").status_code == 403


def test_admin_can_reset_whatsapp_followup_suppression(monkeypatch):
    engine = StaffEngine()
    executed = {}

    def execute(statement, parameters=None):
        executed["sql"] = str(statement)
        executed["parameters"] = parameters
        return Result(scalar=True)

    engine.connection.execute = execute
    monkeypatch.setattr(staff, "engine", engine)
    monkeypatch.setitem(
        main.app.dependency_overrides,
        staff.admin_user,
        lambda: {"user_id": 1, "user_type_id": 1, "status": 1},
    )

    response = TestClient(main.app).post(
        "/admin/whatsapp/leads/101/follow-up-suppression/reset",
    )

    assert response.status_code == 200
    assert response.json() == {
        "lead_id": 101,
        "suppression": "cleared",
    }
    assert "admin_reset_whatsapp_followup_suppression" in executed["sql"]
    assert executed["parameters"] == {
        "lead_id": 101,
        "admin_user_id": 1,
    }
