"""PostgreSQL integration coverage for WhatsApp lead capture."""

import hashlib
import hmac
import json
import os
from urllib.parse import urlparse
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

import backend.main as main
import backend.whatsapp_webhook as whatsapp_webhook


TEST_DSN = os.getenv("WHATSAPP_WEBHOOK_TEST_DSN")
TEST_APP_SECRET = "disposable-whatsapp-webhook-integration-secret"
TEST_WHATSAPP_APP_SECRET = "disposable-dedicated-whatsapp-integration-secret"


def _webhook_body(
    *,
    sender: str,
    message_id: str,
    text: str,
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
                            "profile": {"name": "Synthetic WhatsApp Customer"},
                            "wa_id": sender,
                        }],
                        "messages": [{
                            "from": sender,
                            "id": message_id,
                            "timestamp": timestamp,
                            "type": "text",
                            "text": {"body": text},
                        }],
                    },
                }],
            }],
        },
        separators=(",", ":"),
    ).encode("utf-8")


def _post(
    client: TestClient,
    body: bytes,
    *,
    path: str,
    app_secret: str,
):
    signature = hmac.new(
        app_secret.encode("utf-8"),
        body,
        hashlib.sha256,
    ).hexdigest()
    return client.post(
        path,
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": f"sha256={signature}",
        },
    )


@pytest.mark.skipif(
    not TEST_DSN,
    reason=(
        "set WHATSAPP_WEBHOOK_TEST_DSN to the explicitly disposable "
        "whatsapp_webhook_test PostgreSQL database"
    ),
)
@pytest.mark.parametrize(
    ("path", "app_secret"),
    [
        ("/webhook", TEST_APP_SECRET),
        ("/webhooks/whatsapp", TEST_WHATSAPP_APP_SECRET),
    ],
    ids=("legacy-webhook", "dedicated-whatsapp-webhook"),
)
def test_whatsapp_capture_and_duplicate_delivery_in_postgres(
    monkeypatch,
    path,
    app_secret,
):
    parsed = urlparse(TEST_DSN)
    assert parsed.hostname in {"127.0.0.1", "localhost", "::1"}
    assert parsed.path == "/whatsapp_webhook_test"

    run_id = uuid4().hex
    phone = f"+1415{int(run_id[:8], 16) % 10_000_000:07d}"
    sender = phone[1:]
    phone_number_id = f"synthetic-phone-{run_id}"
    business_account_id = f"synthetic-business-{run_id}"
    first_message_id = f"wamid.integration.{run_id}.1"
    second_message_id = f"wamid.integration.{run_id}.2"
    first_event = _webhook_body(
        sender=sender,
        message_id=first_message_id,
        text="First synthetic inquiry",
        timestamp="1793130000",
        phone_number_id=phone_number_id,
        business_account_id=business_account_id,
    )
    second_event = _webhook_body(
        sender=sender,
        message_id=second_message_id,
        text="Fail once synthetic test",
        timestamp="1793130060",
        phone_number_id=phone_number_id,
        business_account_id=business_account_id,
    )
    test_user_id = None
    lead_id = None

    with psycopg.connect(TEST_DSN) as connection:
        with connection.cursor() as cursor:
            assert cursor.execute(
                "SELECT version_num FROM public.alembic_version"
            ).fetchone() == ("20261107_31",)
            cursor.execute(
                """
                INSERT INTO public.market_sources
                    (market_source_id, name)
                VALUES (4, 'WhatsApp')
                ON CONFLICT (name) DO NOTHING
                """
            )
            cursor.execute(
                "SELECT market_source_id FROM public.market_sources "
                "WHERE name = 'WhatsApp'"
            )
            assert cursor.fetchone() == (4,)
            cursor.execute(
                """
                INSERT INTO public.user_types (user_type_id, name)
                VALUES (3, 'Sales Person')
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
                VALUES (
                    'Synthetic WhatsApp integration agent',
                    %(email)s,
                    'synthetic-only',
                    3,
                    1
                )
                RETURNING user_id
                """,
                {"email": f"whatsapp-{run_id}@example.invalid"},
            )
            test_user_id = cursor.fetchone()[0]

    monkeypatch.setenv("META_APP_SECRET", TEST_APP_SECRET)
    monkeypatch.setenv("WHATSAPP_APP_SECRET", TEST_WHATSAPP_APP_SECRET)
    monkeypatch.setenv("WHATSAPP_INITIAL_AUTO_REPLY_ENABLED", "false")
    monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", "false")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", phone_number_id)
    monkeypatch.setenv("WHATSAPP_BUSINESS_ACCOUNT_ID", business_account_id)
    monkeypatch.setattr(
        whatsapp_webhook,
        "_database_connection",
        lambda: psycopg.connect(TEST_DSN),
    )

    try:
        with psycopg.connect(TEST_DSN) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    CREATE OR REPLACE FUNCTION
                        public.fail_synthetic_whatsapp_message()
                    RETURNS trigger
                    LANGUAGE plpgsql
                    AS $function$
                    BEGIN
                        RAISE EXCEPTION USING
                            ERRCODE = 'P0001',
                            MESSAGE = 'synthetic WhatsApp failure test';
                    END;
                    $function$
                    """
                )
                cursor.execute(
                    """
                    CREATE TRIGGER
                        trg_test_fail_synthetic_whatsapp_message
                    BEFORE INSERT ON public.lead_messages
                    FOR EACH ROW
                    WHEN (NEW.messages = 'Fail once synthetic test')
                    EXECUTE FUNCTION
                        public.fail_synthetic_whatsapp_message()
                    """
                )
        with TestClient(main.app) as client:
            first = _post(
                client,
                first_event,
                path=path,
                app_secret=app_secret,
            )
            duplicate = _post(
                client,
                first_event,
                path=path,
                app_secret=app_secret,
            )
            failed_attempt = _post(
                client,
                second_event,
                path=path,
                app_secret=app_secret,
            )

        assert failed_attempt.status_code == 500
        with psycopg.connect(TEST_DSN) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    DROP TRIGGER trg_test_fail_synthetic_whatsapp_message
                    ON public.lead_messages
                    """
                )
                cursor.execute(
                    """
                    DROP FUNCTION
                        public.fail_synthetic_whatsapp_message()
                    """
                )
        with TestClient(main.app) as client:
            second = _post(
                client,
                second_event,
                path=path,
                app_secret=app_secret,
            )
        assert (
            first.status_code
            == duplicate.status_code
            == second.status_code
            == 200
        )
        assert first.json()["stored_messages"] == 1
        assert duplicate.json()["stored_messages"] == 0
        assert second.json()["stored_messages"] == 1

        with psycopg.connect(TEST_DSN) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT lead_id, name, phone, source, market_source_id
                    FROM public.leads
                    WHERE canonical_phone = %s
                    """,
                    (phone,),
                )
                lead = cursor.fetchone()
                assert lead is not None
                lead_id = lead[0]
                assert lead[1] == "Synthetic WhatsApp Customer"
                assert lead[2] == phone
                assert lead[3] == "WhatsApp"
                assert lead[4] == 4

                cursor.execute(
                    """
                    SELECT count(*)
                    FROM public.lead_messages
                    WHERE message_lead_id = %s
                    """,
                    (lead_id,),
                )
                assert cursor.fetchone() == (2,)

                cursor.execute(
                    """
                    SELECT count(*)
                    FROM public.whatsapp_processed_messages
                    WHERE message_id IN (%s, %s)
                      AND lead_id = %s
                    """,
                    (first_message_id, second_message_id, lead_id),
                )
                assert cursor.fetchone() == (2,)
    finally:
        with psycopg.connect(TEST_DSN) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    DROP TRIGGER IF EXISTS
                        trg_test_fail_synthetic_whatsapp_message
                    ON public.lead_messages
                    """
                )
                cursor.execute(
                    """
                    DROP FUNCTION IF EXISTS
                        public.fail_synthetic_whatsapp_message()
                    """
                )
                if lead_id is None:
                    cursor.execute(
                        """
                        SELECT lead_id
                        FROM public.leads
                        WHERE canonical_phone = %s
                        """,
                        (phone,),
                    )
                    row = cursor.fetchone()
                    lead_id = row[0] if row is not None else None
                if lead_id is not None:
                    cursor.execute(
                        """
                        DELETE FROM public.whatsapp_processed_messages
                        WHERE message_id IN (%s, %s)
                        """,
                        (first_message_id, second_message_id),
                    )
                    cursor.execute(
                        """
                        DELETE FROM public.lead_assignment_reminders
                        WHERE lead_id = %s
                        """,
                        (lead_id,),
                    )
                    cursor.execute(
                        """
                        DELETE FROM public.notification_table
                        WHERE lead_id = %s
                        """,
                        (lead_id,),
                    )
                    cursor.execute(
                        """
                        DELETE FROM public.lead_assignments
                        WHERE lead_id = %s
                        """,
                        (lead_id,),
                    )
                    cursor.execute(
                        """
                        DELETE FROM public.lead_messages
                        WHERE message_lead_id = %s
                        """,
                        (lead_id,),
                    )
                    cursor.execute(
                        "DELETE FROM public.leads WHERE lead_id = %s",
                        (lead_id,),
                    )
                if test_user_id is not None:
                    cursor.execute(
                        "DELETE FROM public.users WHERE user_id = %s",
                        (test_user_id,),
                    )
