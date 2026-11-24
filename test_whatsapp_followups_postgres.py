"""PostgreSQL integration coverage for WhatsApp follow-up scheduling."""

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
from urllib.parse import urlparse
from uuid import uuid4

import psycopg
import pytest
from sqlalchemy import create_engine
from fastapi.testclient import TestClient

import backend.main as main
import backend.staff as staff
import backend.whatsapp_webhook as whatsapp_webhook


TEST_DSN = os.getenv("WHATSAPP_FOLLOWUPS_TEST_DSN")
TEST_APP_SECRET = "disposable-whatsapp-followups-integration-secret"
TEST_DATABASE_NAME = "whatsapp_followups_test"
TEST_MIGRATION_REVISION = "20261116_36"


def _webhook_body(
    *,
    sender: str,
    message_id: str,
    timestamp: str,
    phone_number_id: str,
    business_account_id: str,
) -> bytes:
    return json.dumps(
        {
            "object": "whatsapp_business_account",
            "entry": [{
                "id": business_account_id,
                "changes": [{
                    "field": "messages",
                    "value": {
                        "metadata": {
                            "phone_number_id": phone_number_id,
                            "display_phone_number": "14155550100",
                        },
                        "contacts": [{
                            "profile": {
                                "name": "Synthetic Follow-up Customer",
                            },
                            "wa_id": sender,
                        }],
                        "messages": [{
                            "from": sender,
                            "id": message_id,
                            "timestamp": timestamp,
                            "type": "text",
                            "text": {"body": "Synthetic integration inquiry"},
                        }],
                    },
                }],
            }],
        },
        separators=(",", ":"),
    ).encode("utf-8")


def _post_signed_webhook(client: TestClient, body: bytes):
    signature = hmac.new(
        TEST_APP_SECRET.encode("utf-8"),
        body,
        hashlib.sha256,
    ).hexdigest()
    return client.post(
        "/webhooks/whatsapp",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": f"sha256={signature}",
        },
    )


def _sqlalchemy_dsn(dsn: str) -> str:
    if dsn.startswith("postgresql://"):
        return dsn.replace("postgresql://", "postgresql+psycopg://", 1)
    if dsn.startswith("postgresql+psycopg://"):
        return dsn
    raise AssertionError(
        "WHATSAPP_FOLLOWUPS_TEST_DSN must use PostgreSQL with psycopg"
    )


def _psycopg_dsn(dsn: str) -> str:
    if dsn.startswith("postgresql+psycopg://"):
        return dsn.replace("postgresql+psycopg://", "postgresql://", 1)
    if dsn.startswith("postgresql://"):
        return dsn
    raise AssertionError(
        "WHATSAPP_FOLLOWUPS_TEST_DSN must use PostgreSQL with psycopg"
    )


@pytest.mark.skipif(
    not TEST_DSN,
    reason=(
        "set WHATSAPP_FOLLOWUPS_TEST_DSN to an explicitly disposable "
        "loopback whatsapp_followups_test PostgreSQL database"
    ),
)
def test_confirmed_outbound_persists_followup_schedule_in_postgres(
    monkeypatch,
):
    parsed = urlparse(TEST_DSN)
    assert parsed.hostname in {"127.0.0.1", "localhost", "::1"}, (
        "Follow-up integration tests are restricted to a loopback PostgreSQL "
        "host"
    )
    assert parsed.path == f"/{TEST_DATABASE_NAME}", (
        "Follow-up integration tests require the dedicated "
        f"{TEST_DATABASE_NAME} database"
    )

    run_id = uuid4().hex
    nxx = 200 + int(run_id[:4], 16) % 800
    line = int(run_id[4:8], 16) % 10_000
    phone = f"+1415{nxx:03d}{line:04d}"
    sender = phone[1:]
    phone_number_id = f"synthetic-phone-{run_id}"
    business_account_id = f"synthetic-business-{run_id}"
    inbound_message_id = f"wamid.followup.integration.{run_id}.inbound"
    provider_message_id = f"wamid.followup.integration.{run_id}.outbound"
    identity_review_reference = f"integration/followup/{run_id}"
    timestamp = str(
        int((datetime.now(timezone.utc) - timedelta(seconds=5)).timestamp())
    )
    inbound_event = _webhook_body(
        sender=sender,
        message_id=inbound_message_id,
        timestamp=timestamp,
        phone_number_id=phone_number_id,
        business_account_id=business_account_id,
    )

    test_user_id = None
    admin_user_id = None
    lead_id = None
    database_engine = create_engine(
        _sqlalchemy_dsn(TEST_DSN),
        pool_pre_ping=True,
    )
    psycopg_dsn = _psycopg_dsn(TEST_DSN)

    try:
        with psycopg.connect(psycopg_dsn) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT current_database()")
                assert cursor.fetchone() == (TEST_DATABASE_NAME,)
                cursor.execute(
                    "SELECT version_num FROM public.alembic_version"
                )
                assert cursor.fetchall() == [(TEST_MIGRATION_REVISION,)], (
                    "Apply the project's migrations to "
                    f"{TEST_DATABASE_NAME} through "
                    f"{TEST_MIGRATION_REVISION} before running this test"
                )
                for table_name in (
                    "whatsapp_customer_followup_sequences",
                    "whatsapp_customer_followup_stages",
                    "whatsapp_customer_followup_suppressions",
                    "whatsapp_manual_send_attempts",
                ):
                    cursor.execute(
                        "SELECT to_regclass(%s)",
                        (f"public.{table_name}",),
                    )
                    assert cursor.fetchone() == (f"public.{table_name}",)

                cursor.execute(
                    """
                    INSERT INTO public.market_sources (name)
                    VALUES ('WhatsApp')
                    ON CONFLICT (name) DO NOTHING
                    """
                )
                cursor.execute(
                    """
                    INSERT INTO public.user_types (user_type_id, name)
                    VALUES (1, 'Admin'), (3, 'Sales Person')
                    ON CONFLICT (user_type_id) DO NOTHING
                    """
                )
                cursor.execute(
                    """
                    INSERT INTO public.assigned_type (assigned_type_id, name)
                    VALUES (2, 'ROUND ROBIN')
                    ON CONFLICT (assigned_type_id) DO NOTHING
                    """
                )
                cursor.execute(
                    """
                    INSERT INTO public.notification_types (id, name)
                    VALUES (1, 'lead_assigned')
                    ON CONFLICT (id) DO NOTHING
                    """
                )
                cursor.execute(
                    """
                    INSERT INTO public.users
                        (first_name, email, password, user_type_id, status)
                    VALUES
                        ('Synthetic Follow-up Admin', %s, 'synthetic-only',
                         1, 1)
                    RETURNING user_id
                    """,
                    (f"followup-admin-{run_id}@example.invalid",),
                )
                admin_user_id = cursor.fetchone()[0]
                cursor.execute(
                    """
                    INSERT INTO public.users
                        (first_name, email, password, user_type_id, status)
                    VALUES
                        ('Synthetic Follow-up Salesperson', %s,
                         'synthetic-only', 3, 1)
                    RETURNING user_id
                    """,
                    (f"followup-sales-{run_id}@example.invalid",),
                )
                test_user_id = cursor.fetchone()[0]

        monkeypatch.setenv("META_APP_SECRET", TEST_APP_SECRET)
        monkeypatch.setenv("WHATSAPP_INITIAL_AUTO_REPLY_ENABLED", "false")
        monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", "false")
        monkeypatch.setenv("WHATSAPP_GRAPH_API_VERSION", "v23.0")
        monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "synthetic-test-token")
        monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", phone_number_id)
        monkeypatch.setenv("WHATSAPP_BUSINESS_ACCOUNT_ID", business_account_id)
        monkeypatch.setattr(staff, "engine", database_engine)
        monkeypatch.setattr(
            whatsapp_webhook,
            "_database_connection",
            lambda: psycopg.connect(psycopg_dsn),
        )
        monkeypatch.setitem(
            main.app.dependency_overrides,
            staff.sales_person_user,
            lambda: {
                "user_id": test_user_id,
                "user_type_id": 3,
                "status": 1,
            },
        )

        provider_calls = []

        class MockProviderResponse:
            ok = True

            @staticmethod
            def json():
                return {"messages": [{"id": provider_message_id}]}

        def mock_provider_post(url, **kwargs):
            provider_calls.append((url, kwargs))
            return MockProviderResponse()

        monkeypatch.setattr(staff.requests, "post", mock_provider_post)

        with TestClient(main.app) as client:
            inbound_response = _post_signed_webhook(client, inbound_event)
            assert inbound_response.status_code == 200
            assert inbound_response.json()["stored_messages"] == 1

            with psycopg.connect(psycopg_dsn) as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT lead_id
                        FROM public.leads
                        WHERE phone = %s
                        """,
                        (sender,),
                    )
                    row = cursor.fetchone()
                    assert row is not None
                    lead_id = row[0]
                    cursor.execute(
                        """
                        SELECT public.apply_lead_canonical_phone_review(
                            %s, %s, %s, 'US', %s, %s
                        )
                        """,
                        (
                            lead_id,
                            sender,
                            phone,
                            identity_review_reference,
                            admin_user_id,
                        ),
                    )
                    assert cursor.fetchone() == ("verified",)
                    cursor.execute(
                        """
                        UPDATE public.lead_assignments
                        SET unassigned_at = CURRENT_TIMESTAMP
                        WHERE lead_id = %s
                          AND unassigned_at IS NULL
                        """,
                        (lead_id,),
                    )
                    cursor.execute(
                        """
                        INSERT INTO public.lead_assignments
                            (id, lead_id, user_id, assigned_type_id)
                        VALUES (
                            nextval(
                                'public.lead_assignments_id_seq'
                            ),
                            %s, %s, 2
                        )
                        """,
                        (lead_id, test_user_id),
                    )

            outbound_response = client.post(
                f"/staff/sales-person/leads/{lead_id}/messages",
                json={"message": "Synthetic integration message"},
            )

        assert outbound_response.status_code == 200, outbound_response.text
        assert outbound_response.json()["follow_up_scheduled"] is True
        assert len(provider_calls) == 1
        assert provider_calls[0][0].endswith(
            f"/{phone_number_id}/messages"
        )
        assert provider_calls[0][1]["json"]["to"] == sender
        assert provider_calls[0][1]["json"]["text"]["body"] == (
            "Synthetic integration message"
        )

        with psycopg.connect(psycopg_dsn) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT attempt.status,
                           attempt.provider_message_id,
                           attempt.accepted_at,
                           sequence.sequence_id,
                           sequence.status,
                           sequence.trigger_message_id
                    FROM public.whatsapp_manual_send_attempts AS attempt
                    JOIN public.whatsapp_customer_followup_sequences
                        AS sequence
                      ON sequence.trigger_message_id =
                         attempt.provider_message_id
                    WHERE attempt.lead_id = %s
                      AND attempt.provider_message_id = %s
                    """,
                    (lead_id, provider_message_id),
                )
                attempt_and_sequence = cursor.fetchone()
                assert attempt_and_sequence is not None
                assert attempt_and_sequence[0] == "accepted"
                assert attempt_and_sequence[1] == provider_message_id
                accepted_at = attempt_and_sequence[2]
                sequence_id = attempt_and_sequence[3]
                assert attempt_and_sequence[4] == "active"
                assert attempt_and_sequence[5] == provider_message_id

                cursor.execute(
                    """
                    SELECT count(*)
                    FROM public.whatsapp_customer_followup_sequences
                    WHERE trigger_message_id = %s
                    """,
                    (provider_message_id,),
                )
                assert cursor.fetchone() == (1,)

                cursor.execute(
                    """
                    SELECT stage, status, due_at
                    FROM public.whatsapp_customer_followup_stages
                    WHERE sequence_id = %s
                    ORDER BY stage
                    """,
                    (sequence_id,),
                )
                stages = cursor.fetchall()

        assert [row[0] for row in stages] == [1, 2]
        assert [row[1] for row in stages] == ["pending", "pending"]
        assert stages[0][2] == accepted_at + timedelta(hours=24)
        assert stages[1][2] == accepted_at + timedelta(hours=48)
    finally:
        try:
            with psycopg.connect(psycopg_dsn) as connection:
                with connection.cursor() as cursor:
                    if lead_id is None:
                        cursor.execute(
                            "SELECT lead_id FROM public.leads WHERE phone = %s",
                            (sender,),
                        )
                        row = cursor.fetchone()
                        lead_id = row[0] if row is not None else None
                    if lead_id is not None:
                        cursor.execute(
                            """
                            DELETE FROM public.whatsapp_manual_send_attempts
                            WHERE lead_id = %s
                            """,
                            (lead_id,),
                        )
                        cursor.execute(
                            """
                            DELETE FROM public.lead_assignment_reminders
                            WHERE lead_id = %s
                            """,
                            (lead_id,),
                        )
                        cursor.execute(
                            "DELETE FROM public.notification_table "
                            "WHERE lead_id = %s",
                            (lead_id,),
                        )
                        cursor.execute(
                            "DELETE FROM public.lead_assignments "
                            "WHERE lead_id = %s",
                            (lead_id,),
                        )
                        cursor.execute(
                            "DELETE FROM public.lead_messages "
                            "WHERE message_lead_id = %s",
                            (lead_id,),
                        )
                        cursor.execute(
                            "DELETE FROM public.leads WHERE lead_id = %s",
                            (lead_id,),
                        )
                    cursor.execute(
                        """
                        DELETE FROM public.whatsapp_processed_messages
                        WHERE message_id = %s
                        """,
                        (inbound_message_id,),
                    )
                    cursor.execute(
                        """
                        DELETE FROM public.lead_phone_identity_reviews
                        WHERE evidence_reference = %s
                        """,
                        (identity_review_reference,),
                    )
                    if admin_user_id is not None:
                        cursor.execute(
                            "DELETE FROM public.users WHERE user_id = %s",
                            (admin_user_id,),
                        )
                    if test_user_id is not None:
                        cursor.execute(
                            "DELETE FROM public.users WHERE user_id = %s",
                            (test_user_id,),
                        )
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT count(*) FROM public.leads WHERE phone = %s",
                        (sender,),
                    )
                    assert cursor.fetchone() == (0,)
                    cursor.execute(
                        """
                        SELECT count(*)
                        FROM public.whatsapp_manual_send_attempts
                        WHERE provider_message_id = %s
                        """,
                        (provider_message_id,),
                    )
                    assert cursor.fetchone() == (0,)
                    cursor.execute(
                        """
                        SELECT count(*)
                        FROM public.whatsapp_customer_followup_sequences
                        WHERE trigger_message_id = %s
                        """,
                        (provider_message_id,),
                    )
                    assert cursor.fetchone() == (0,)
                    cursor.execute(
                        """
                        SELECT count(*)
                        FROM public.whatsapp_processed_messages
                        WHERE message_id = %s
                        """,
                        (inbound_message_id,),
                    )
                    assert cursor.fetchone() == (0,)
                    if test_user_id is not None:
                        cursor.execute(
                            """
                            SELECT count(*)
                            FROM public.users
                            WHERE user_id = %s
                            """,
                            (test_user_id,),
                        )
                        assert cursor.fetchone() == (0,)
                    if admin_user_id is not None:
                        cursor.execute(
                            """
                            SELECT count(*)
                            FROM public.users
                            WHERE user_id = %s
                            """,
                            (admin_user_id,),
                        )
                        assert cursor.fetchone() == (0,)
        finally:
            database_engine.dispose()
