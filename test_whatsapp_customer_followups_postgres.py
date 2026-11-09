import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier, Lock
from urllib.parse import urlparse
from uuid import uuid4

import psycopg
import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

import backend.staff as staff
import backend.whatsapp_customer_followups as followups
import backend.whatsapp_webhook as webhook


TEST_DSN = os.getenv("WHATSAPP_FOLLOWUP_PG_TEST_DSN")
EXPECTED_REVISION = "20261107_31"


@pytest.fixture(autouse=True)
def disable_whatsapp_automation(monkeypatch):
    monkeypatch.setenv("WHATSAPP_INITIAL_AUTO_REPLY_ENABLED", "false")
    monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", "false")


def _validate_dsn(dsn: str) -> None:
    parsed = urlparse(dsn)
    assert parsed.scheme in {"postgresql", "postgresql+psycopg"}
    assert parsed.hostname == "127.0.0.1"
    assert parsed.port == 55439
    assert parsed.path == "/whatsapp_test"
    assert parsed.username == "test_admin"


@pytest.fixture(scope="session")
def followup_database():
    if not TEST_DSN:
        pytest.skip(
            "set WHATSAPP_FOLLOWUP_PG_TEST_DSN to the explicitly disposable "
            "127.0.0.1:55439/whatsapp_test PostgreSQL 17 target"
        )

    _validate_dsn(TEST_DSN)
    with psycopg.connect(TEST_DSN, connect_timeout=5) as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        metadata = connection.execute(
            """
            SELECT current_database(), current_user,
                   current_setting('server_version_num')
            """
        ).fetchone()
        assert metadata[0] == "whatsapp_test"
        assert metadata[1] == "test_admin"
        assert metadata[2].startswith("17")
        assert connection.execute(
            "SELECT version_num FROM public.alembic_version"
        ).fetchone() == (EXPECTED_REVISION,)
        assert connection.execute(
            """
            SELECT count(*)
            FROM information_schema.tables
            WHERE table_schema = 'public'
              AND table_name IN (
                  'whatsapp_customer_followup_sequences',
                  'whatsapp_customer_followup_stages'
              )
            """
        ).fetchone() == (2,)

    engine_url = make_url(TEST_DSN).set(drivername="postgresql+psycopg")
    engine = create_engine(engine_url, poolclass=NullPool)
    monkeypatch_state = {"pids": [], "lock": Lock()}

    @event.listens_for(engine, "connect")
    def record_backend_pid(dbapi_connection, _connection_record):
        with dbapi_connection.cursor() as cursor:
            cursor.execute("SELECT pg_backend_pid()")
            backend_pid = cursor.fetchone()[0]
        with monkeypatch_state["lock"]:
            monkeypatch_state["pids"].append(backend_pid)

    yield engine, monkeypatch_state
    engine.dispose()


@pytest.fixture
def followup_fixture(followup_database):
    engine, _state = followup_database
    unique = uuid4().hex
    phone = f"+1555{int(unique[:12], 16) % 10_000_000_000:010d}"
    with psycopg.connect(TEST_DSN) as connection:
        salesperson_id = connection.execute(
            """
            INSERT INTO public.users
                (first_name, email, password, user_type_id, status)
            VALUES (
                'Follow-up concurrency test', %s, 'synthetic-only', 3, 1
            )
            RETURNING user_id
            """,
            (f"followup-{unique}@example.invalid",),
        ).fetchone()[0]
        lead_id = connection.execute(
            """
            INSERT INTO public.leads
                (name, phone, canonical_phone, created_at, updated_at)
            VALUES (%s, %s, %s, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            RETURNING lead_id
            """,
            (f"Follow-up concurrency {unique}", phone, phone),
        ).fetchone()[0]
        sequence_id = connection.execute(
            """
            INSERT INTO public.whatsapp_customer_followup_sequences
                (lead_id, sales_person_id, trigger_message_id, started_at,
                 trigger_received_at, status)
            VALUES (
                %s, %s, %s, CURRENT_TIMESTAMP - INTERVAL '1 hour',
                NULL, 'active'
            )
            RETURNING sequence_id
            """,
            (lead_id, salesperson_id, f"wamid.followup-test.{unique}"),
        ).fetchone()[0]
        connection.execute(
            """
            INSERT INTO public.whatsapp_customer_followup_stages
                (sequence_id, stage, due_at, status)
            VALUES
                (%s, 1, CURRENT_TIMESTAMP - INTERVAL '1 minute', 'pending'),
                (%s, 2, CURRENT_TIMESTAMP + INTERVAL '9 minutes', 'pending')
            RETURNING stage_id
            """,
            (sequence_id, sequence_id),
        )
        stage_ids = connection.execute(
            """
            SELECT stage_id
            FROM public.whatsapp_customer_followup_stages
            WHERE sequence_id = %s
            ORDER BY stage
            """,
            (sequence_id,),
        ).fetchall()
        connection.commit()

    fixture = {
        "lead_id": lead_id,
        "salesperson_id": salesperson_id,
        "sequence_id": sequence_id,
        "stage1_id": stage_ids[0][0],
        "stage2_id": stage_ids[1][0],
        "phone": phone,
        "unique": unique,
        "extra_sequence_ids": [],
    }
    original_engine = followups.engine
    followups.engine = engine
    try:
        yield fixture
    finally:
        followups.engine = original_engine
        with psycopg.connect(TEST_DSN) as connection:
            connection.execute(
                """
                DELETE FROM public.lead_messages
                WHERE message_lead_id = %s
                """,
                (lead_id,),
            )
            connection.execute(
                """
                DELETE FROM public.whatsapp_processed_messages
                WHERE lead_id = %s
                """,
                (lead_id,),
            )
            connection.execute(
                """
                DELETE FROM public.whatsapp_customer_followup_stages
                WHERE sequence_id = ANY(%s)
                """,
                ([sequence_id, *fixture["extra_sequence_ids"]],),
            )
            connection.execute(
                """
                DELETE FROM public.whatsapp_customer_followup_sequences
                WHERE sequence_id = ANY(%s)
                """,
                ([sequence_id, *fixture["extra_sequence_ids"]],),
            )
            connection.execute(
                "DELETE FROM public.leads WHERE lead_id = %s",
                (lead_id,),
            )
            connection.execute(
                "DELETE FROM public.users WHERE user_id = %s",
                (salesperson_id,),
            )
            connection.commit()


def _stage_statuses(connection, sequence_id):
    return connection.execute(
        """
        SELECT stage, status
        FROM public.whatsapp_customer_followup_stages
        WHERE sequence_id = %s
        ORDER BY stage
        """,
        (sequence_id,),
    ).fetchall()


@pytest.mark.skipif(not TEST_DSN, reason="disposable PostgreSQL 17 DSN unset")
def test_concurrent_worker_claims_only_one_due_stage(
    followup_database, followup_fixture
):
    engine, state = followup_database
    fixture = followup_fixture
    barrier = Barrier(2)

    def claim():
        barrier.wait(timeout=10)
        return followups._claim_due_stage(fixture["lead_id"])

    with ThreadPoolExecutor(max_workers=2) as executor:
        claims = list(executor.map(lambda _index: claim(), range(2)))

    assert sum(claim is not None for claim in claims) == 1
    with psycopg.connect(TEST_DSN) as connection:
        assert _stage_statuses(connection, fixture["sequence_id"]) == [
            (1, "processing"),
            (2, "pending"),
        ]
    assert len(set(state["pids"])) >= 2
    assert engine.pool.__class__ is NullPool


@pytest.mark.skipif(not TEST_DSN, reason="disposable PostgreSQL 17 DSN unset")
def test_customer_reply_racing_worker_claim_cancels_claimed_stage(
    followup_fixture,
):
    fixture = followup_fixture
    barrier = Barrier(2)
    reply_at = datetime.now(timezone.utc)

    def claim():
        barrier.wait(timeout=10)
        return followups._claim_due_stage(fixture["lead_id"])

    def cancel_reply():
        barrier.wait(timeout=10)
        with psycopg.connect(TEST_DSN) as connection:
            connection.execute(
                "SELECT lead_id FROM public.leads WHERE lead_id = %s FOR UPDATE",
                (fixture["lead_id"],),
            )
            with connection.cursor() as cursor:
                webhook._cancel_customer_followups(
                    cursor, fixture["lead_id"], reply_at
                )
            connection.commit()

    with ThreadPoolExecutor(max_workers=2) as executor:
        claim_future = executor.submit(claim)
        cancel_future = executor.submit(cancel_reply)
        claimed = claim_future.result(timeout=15)
        cancel_future.result(timeout=15)

    with psycopg.connect(TEST_DSN) as connection:
        assert _stage_statuses(connection, fixture["sequence_id"]) == [
            (1, "cancelled"),
            (2, "cancelled"),
        ]
        assert connection.execute(
            """
            SELECT status
            FROM public.whatsapp_customer_followup_sequences
            WHERE sequence_id = %s
            """,
            (fixture["sequence_id"],),
        ).fetchone() == ("cancelled",)

    if claimed is not None:
        assert followups._prepare_claimed_stage(claimed) == "cancelled"


@pytest.mark.skipif(not TEST_DSN, reason="disposable PostgreSQL 17 DSN unset")
def test_customer_reply_cancels_processing_stage(
    followup_fixture,
):
    fixture = followup_fixture
    claim = followups._claim_due_stage(fixture["lead_id"])
    assert claim is not None

    with psycopg.connect(TEST_DSN) as connection:
        connection.execute(
            "SELECT lead_id FROM public.leads WHERE lead_id = %s FOR UPDATE",
            (fixture["lead_id"],),
        )
        with connection.cursor() as cursor:
            webhook._cancel_customer_followups(
                cursor,
                fixture["lead_id"],
                datetime.now(timezone.utc),
            )
        connection.commit()

    with psycopg.connect(TEST_DSN) as connection:
        assert _stage_statuses(connection, fixture["sequence_id"]) == [
            (1, "cancelled"),
            (2, "cancelled"),
        ]
    assert followups._prepare_claimed_stage(claim) == "cancelled"


@pytest.mark.skipif(not TEST_DSN, reason="disposable PostgreSQL 17 DSN unset")
def test_new_manual_message_replaces_old_cycle_and_processing_stage(
    followup_database, followup_fixture
):
    engine, _state = followup_database
    fixture = followup_fixture
    accepted_at = datetime.now(timezone.utc)

    with psycopg.connect(TEST_DSN) as connection:
        connection.execute(
            """
            UPDATE public.whatsapp_customer_followup_stages
            SET status = 'processing'
            WHERE sequence_id = %s AND stage = 1
            """,
            (fixture["sequence_id"],),
        )
        connection.commit()

    with engine.begin() as connection:
        connection.execute(
            text(
                "SELECT lead_id FROM public.leads "
                "WHERE lead_id = :lead_id FOR UPDATE"
            ),
            {"lead_id": fixture["lead_id"]},
        )
        assert staff._cancel_active_manual_followups(
            connection,
            lead_id=fixture["lead_id"],
            accepted_at=accepted_at,
        )
        new_sequence_id = connection.execute(
            text(
                """
                INSERT INTO public.whatsapp_customer_followup_sequences
                    (lead_id, sales_person_id, trigger_message_id, started_at,
                     status)
                VALUES (:lead_id, :salesperson_id, :message_id, :accepted_at,
                        'active')
                RETURNING sequence_id
                """
            ),
            {
                "lead_id": fixture["lead_id"],
                "salesperson_id": fixture["salesperson_id"],
                "message_id": f"wamid.replacement.{fixture['unique']}",
                "accepted_at": accepted_at,
            },
        ).scalar_one()
        fixture["extra_sequence_ids"].append(new_sequence_id)
        connection.execute(
            text(
                """
                INSERT INTO public.whatsapp_customer_followup_stages
                    (sequence_id, stage, due_at, status)
                VALUES
                    (:sequence_id, 1, :accepted_at + INTERVAL '5 minutes',
                     'pending'),
                    (:sequence_id, 2, :accepted_at + INTERVAL '10 minutes',
                     'pending')
                """
            ),
            {
                "sequence_id": new_sequence_id,
                "accepted_at": accepted_at,
            },
        )

    with psycopg.connect(TEST_DSN) as connection:
        assert connection.execute(
            """
            SELECT status
            FROM public.whatsapp_customer_followup_sequences
            WHERE sequence_id = %s
            """,
            (fixture["sequence_id"],),
        ).fetchone() == ("cancelled",)
        assert _stage_statuses(connection, fixture["sequence_id"]) == [
            (1, "cancelled"),
            (2, "cancelled"),
        ]
        assert connection.execute(
            """
            SELECT status
            FROM public.whatsapp_customer_followup_sequences
            WHERE sequence_id = %s
            """,
            (new_sequence_id,),
        ).fetchone() == ("active",)
        assert _stage_statuses(connection, new_sequence_id) == [
            (1, "pending"),
            (2, "pending"),
        ]


@pytest.mark.skipif(not TEST_DSN, reason="disposable PostgreSQL 17 DSN unset")
def test_confirmed_followup_one_schedules_stage_two_from_accepted_at(
    monkeypatch, followup_database, followup_fixture
):
    engine, _state = followup_database
    fixture = followup_fixture
    with psycopg.connect(TEST_DSN) as connection:
        connection.execute(
            """
            UPDATE public.whatsapp_customer_followup_stages
            SET status = CASE stage WHEN 1 THEN 'processing' ELSE 'pending' END
            WHERE sequence_id = %s
            """,
            (fixture["sequence_id"],),
        )
        connection.commit()

    monkeypatch.setattr(
        followups.requests,
        "post",
        lambda *_args, **_kwargs: pytest.fail(
            "Meta must not be called by the database outcome test"
        ),
    )
    followups._record_send_outcome(
        {
            "sequence_id": fixture["sequence_id"],
            "stage_id": fixture["stage1_id"],
            "lead_id": fixture["lead_id"],
            "stage_number": 1,
            "sales_person_id": fixture["salesperson_id"],
            "second_delay_minutes": 10,
            "message": "Existing Follow-up 1 template",
        },
        "sent",
        provider_message_id=f"wamid.confirmed.{fixture['unique']}",
    )

    with psycopg.connect(TEST_DSN) as connection:
        accepted_at, stage_status, due_at = connection.execute(
            """
            SELECT first_stage.accepted_at,
                   second_stage.status,
                   second_stage.due_at
            FROM public.whatsapp_customer_followup_stages AS first_stage
            JOIN public.whatsapp_customer_followup_stages AS second_stage
              ON second_stage.sequence_id = first_stage.sequence_id
             AND second_stage.stage = 2
            WHERE first_stage.sequence_id = %s
              AND first_stage.stage = 1
            """,
            (fixture["sequence_id"],),
        ).fetchone()
        assert stage_status == "pending"
        assert due_at == accepted_at + timedelta(minutes=10)


@pytest.mark.skipif(not TEST_DSN, reason="disposable PostgreSQL 17 DSN unset")
@pytest.mark.parametrize("sequence_status", ["cancelled", "completed"])
def test_late_confirmed_outcome_never_reactivates_sequence(
    followup_fixture, sequence_status
):
    fixture = followup_fixture
    with psycopg.connect(TEST_DSN) as connection:
        connection.execute(
            """
            UPDATE public.whatsapp_customer_followup_sequences
            SET status = %s
            WHERE sequence_id = %s
            """,
            (sequence_status, fixture["sequence_id"]),
        )
        connection.execute(
            """
            UPDATE public.whatsapp_customer_followup_stages
            SET status = 'cancelled'
            WHERE sequence_id = %s
            """,
            (fixture["sequence_id"],),
        )
        connection.commit()

    provider_id = f"wamid.late.{fixture['unique']}"
    followups._record_send_outcome(
        {
            "sequence_id": fixture["sequence_id"],
            "stage_id": fixture["stage1_id"],
            "lead_id": fixture["lead_id"],
            "stage_number": 1,
            "sales_person_id": fixture["salesperson_id"],
            "second_delay_minutes": 10,
            "message": "Existing Follow-up 1 template",
        },
        "sent",
        provider_message_id=provider_id,
    )

    with psycopg.connect(TEST_DSN) as connection:
        assert connection.execute(
            """
            SELECT status
            FROM public.whatsapp_customer_followup_sequences
            WHERE sequence_id = %s
            """,
            (fixture["sequence_id"],),
        ).fetchone() == (sequence_status,)
        assert _stage_statuses(connection, fixture["sequence_id"]) == [
            (1, "cancelled"),
            (2, "cancelled"),
        ]
        assert connection.execute(
            """
            SELECT provider_message_id, accepted_at
            FROM public.whatsapp_customer_followup_stages
            WHERE stage_id = %s
            """,
            (fixture["stage1_id"],),
        ).fetchone()[0] == provider_id
        assert connection.execute(
            """
            SELECT count(*)
            FROM public.lead_messages
            WHERE message_lead_id = %s
              AND messages =
                    '[[crm-sales-person-outgoing-v1]]'
                    || 'Existing Follow-up 1 template'
            """,
            (fixture["lead_id"],),
        ).fetchone() == (1,)


@pytest.mark.skipif(not TEST_DSN, reason="disposable PostgreSQL 17 DSN unset")
def test_stale_unknown_late_acceptance_is_audited_once_without_reactivation(
    followup_fixture,
):
    fixture = followup_fixture
    with psycopg.connect(TEST_DSN) as connection:
        connection.execute(
            """
            UPDATE public.whatsapp_customer_followup_sequences
            SET status = 'completed'
            WHERE sequence_id = %s
            """,
            (fixture["sequence_id"],),
        )
        connection.execute(
            """
            UPDATE public.whatsapp_customer_followup_stages
            SET status = CASE stage WHEN 1 THEN 'unknown' ELSE 'cancelled' END,
                reason = 'stale_claim_outcome_unknown'
            WHERE sequence_id = %s
            """,
            (fixture["sequence_id"],),
        )
        connection.commit()

    prepared = {
        "sequence_id": fixture["sequence_id"],
        "stage_id": fixture["stage1_id"],
        "lead_id": fixture["lead_id"],
        "stage_number": 1,
        "sales_person_id": fixture["salesperson_id"],
        "second_delay_minutes": 10,
        "message": "Existing Follow-up 1 template",
    }
    provider_id = f"wamid.late-confirmed.{fixture['unique']}"
    followups._record_send_outcome(
        prepared, "sent", provider_message_id=provider_id
    )
    followups._record_send_outcome(
        prepared, "sent", provider_message_id=provider_id
    )

    with psycopg.connect(TEST_DSN) as connection:
        sequence_status, stage_status, recorded_provider_id, accepted_at = (
            connection.execute(
            """
            SELECT sequence.status, stage.status, stage.provider_message_id,
                   stage.accepted_at
            FROM public.whatsapp_customer_followup_sequences AS sequence
            JOIN public.whatsapp_customer_followup_stages AS stage
              ON stage.sequence_id = sequence.sequence_id
            WHERE sequence.sequence_id = %s AND stage.stage = 1
            """,
            (fixture["sequence_id"],),
            ).fetchone()
        )
        assert sequence_status == "completed"
        assert stage_status == "sent"
        assert recorded_provider_id == provider_id
        assert accepted_at is not None
        assert connection.execute(
            """
            SELECT count(*)
            FROM public.lead_messages
            WHERE message_lead_id = %s
              AND messages = %s
            """,
            (
                fixture["lead_id"],
                f"{followups.OUTGOING_MESSAGE_MARKER}"
                "Existing Follow-up 1 template",
            ),
        ).fetchone() == (1,)
        assert _stage_statuses(connection, fixture["sequence_id"]) == [
            (1, "sent"),
            (2, "cancelled"),
        ]


@pytest.mark.skipif(not TEST_DSN, reason="disposable PostgreSQL 17 DSN unset")
def test_unknown_outcome_is_not_saved_as_provider_acceptance(
    followup_fixture,
):
    fixture = followup_fixture
    with psycopg.connect(TEST_DSN) as connection:
        connection.execute(
            """
            UPDATE public.whatsapp_customer_followup_stages
            SET status = CASE stage WHEN 1 THEN 'processing' ELSE 'pending' END
            WHERE sequence_id = %s
            """,
            (fixture["sequence_id"],),
        )
        connection.commit()

    followups._record_send_outcome(
        {
            "sequence_id": fixture["sequence_id"],
            "stage_id": fixture["stage1_id"],
            "lead_id": fixture["lead_id"],
            "stage_number": 1,
            "sales_person_id": fixture["salesperson_id"],
            "second_delay_minutes": 10,
            "message": "Existing Follow-up 1 template",
        },
        "unknown",
        reason="whatsapp_api_outcome_unknown",
    )

    with psycopg.connect(TEST_DSN) as connection:
        assert connection.execute(
            """
            SELECT status, provider_message_id, accepted_at
            FROM public.whatsapp_customer_followup_stages
            WHERE stage_id = %s
            """,
            (fixture["stage1_id"],),
        ).fetchone() == (
            "unknown",
            None,
            None,
        )
        assert connection.execute(
            """
            SELECT status
            FROM public.whatsapp_customer_followup_sequences
            WHERE sequence_id = %s
            """,
            (fixture["sequence_id"],),
        ).fetchone() == ("completed",)
        assert connection.execute(
            """
            SELECT count(*)
            FROM public.lead_messages
            WHERE message_lead_id = %s
              AND messages LIKE %s
            """,
            (
                fixture["lead_id"],
                f"{followups.OUTGOING_MESSAGE_MARKER}%",
            ),
        ).fetchone() == (0,)


@pytest.mark.skipif(not TEST_DSN, reason="disposable PostgreSQL 17 DSN unset")
def test_concurrent_manual_acceptance_records_history_exactly_once(
    followup_database, followup_fixture, monkeypatch
):
    engine, state = followup_database
    monkeypatch.setattr(staff, "engine", engine)
    fixture = followup_fixture
    attempt_id = uuid4()
    provider_id = f"wamid.manual-accepted.{fixture['unique']}"
    accepted_at = datetime.now(timezone.utc)
    with psycopg.connect(TEST_DSN) as connection:
        connection.execute(
            """
            INSERT INTO public.whatsapp_manual_send_attempts
                (attempt_id, lead_id, sales_person_id, phone_e164,
                 message_text, status)
            VALUES (%s, %s, %s, %s, %s, 'unknown')
            """,
            (
                attempt_id,
                fixture["lead_id"],
                fixture["salesperson_id"],
                fixture["phone"],
                "Synthetic manually sent message",
            ),
        )
        connection.commit()

    barrier = Barrier(2)

    def reconcile():
        barrier.wait(timeout=10)
        return staff._record_manual_send_outcome(
            attempt_id,
            fixture["lead_id"],
            "accepted",
            provider_message_id=provider_id,
            accepted_at=accepted_at,
            reconciliation_reference="test-evidence-20261106",
            reconciled_by=1,
        )

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _index: reconcile(), range(2)))
        assert results == [(True, False), (True, False)]
        assert len(set(state["pids"])) >= 2
        with psycopg.connect(TEST_DSN) as connection:
            attempt = connection.execute(
                """
                SELECT status, provider_message_id, history_recorded_at,
                       reconciled_by
                FROM public.whatsapp_manual_send_attempts
                WHERE attempt_id = %s
                """,
                (attempt_id,),
            ).fetchone()
            assert attempt[:2] == ("accepted", provider_id)
            assert attempt[2] is not None
            assert attempt[3] == 1
            assert connection.execute(
                """
                SELECT count(*)
                FROM public.lead_messages
                WHERE message_lead_id = %s
                  AND messages =
                    '[[crm-sales-person-outgoing-v1]]'
                    || 'Synthetic manually sent message'
                """,
                (fixture["lead_id"],),
            ).fetchone() == (1,)
            assert connection.execute(
                """
                SELECT status
                FROM public.whatsapp_customer_followup_sequences
                WHERE sequence_id = %s
                """,
                (fixture["sequence_id"],),
            ).fetchone() == ("cancelled",)
    finally:
        with psycopg.connect(TEST_DSN) as connection:
            connection.execute(
                "DELETE FROM public.whatsapp_manual_send_attempts "
                "WHERE attempt_id = %s",
                (attempt_id,),
            )
            connection.commit()


@pytest.mark.skipif(not TEST_DSN, reason="disposable PostgreSQL 17 DSN unset")
def test_stale_manual_attempt_becomes_unknown_without_retry(
    followup_database, followup_fixture, monkeypatch
):
    engine, _state = followup_database
    monkeypatch.setattr(followups, "engine", engine)
    fixture = followup_fixture
    attempt_id = uuid4()
    with psycopg.connect(TEST_DSN) as connection:
        connection.execute(
            """
            INSERT INTO public.whatsapp_manual_send_attempts
                (attempt_id, lead_id, sales_person_id, phone_e164,
                 message_text, status, started_at)
            VALUES (
                %s, %s, %s, %s, 'Synthetic uncertain message',
                'processing', CURRENT_TIMESTAMP - INTERVAL '10 minutes'
            )
            """,
            (
                attempt_id,
                fixture["lead_id"],
                fixture["salesperson_id"],
                fixture["phone"],
            ),
        )
        connection.commit()

    assert followups._recover_stale_manual_send_attempts() == 1
    with psycopg.connect(TEST_DSN) as connection:
        assert connection.execute(
            """
            SELECT status, provider_message_id, outcome_reason
            FROM public.whatsapp_manual_send_attempts
            WHERE attempt_id = %s
            """,
            (attempt_id,),
        ).fetchone() == (
            "unknown",
            None,
            "stale_manual_send_outcome_unknown",
        )
        assert connection.execute(
            "SELECT count(*) FROM public.lead_messages WHERE message_lead_id = %s "
            "AND messages LIKE '[[crm-sales-person-outgoing-v1]]%%'",
            (fixture["lead_id"],),
        ).fetchone() == (0,)
    with psycopg.connect(TEST_DSN) as connection:
        connection.execute(
            "DELETE FROM public.whatsapp_manual_send_attempts "
            "WHERE attempt_id = %s",
            (attempt_id,),
        )
        connection.commit()
