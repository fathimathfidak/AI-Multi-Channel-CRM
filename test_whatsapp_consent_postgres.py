import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Barrier, Event
import time
from urllib.parse import urlparse
from uuid import uuid4

import psycopg
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url


TEST_DSN = os.getenv("CONSENT_TEST_DSN")


def _insert_followup_fixture(conn):
    unique = uuid4().hex
    user_id = conn.execute(
        "SELECT COALESCE(MAX(user_id), 0) + 1 FROM public.users"
    ).fetchone()[0]
    lead_id = conn.execute(
        "SELECT COALESCE(MAX(lead_id), 0) + 1 FROM public.leads"
    ).fetchone()[0]
    phone = f"1555{int(unique[:8], 16) % 10000000:07d}"
    conn.execute(
        """
        INSERT INTO public.users
            (user_id, first_name, email, password, user_type_id, status)
        VALUES (%s, 'Follow-up test user', %s, 'synthetic-only', 3, 1)
        """,
        (user_id, f"followup-{unique}@example.invalid"),
    )
    conn.execute(
        """
        INSERT INTO public.leads
            (lead_id, phone, canonical_phone, created_at, updated_at)
        VALUES (%s, %s, %s, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
        """,
        (lead_id, f"+{phone}", f"+{phone}"),
    )
    sequence_id = conn.execute(
        """
        INSERT INTO public.whatsapp_customer_followup_sequences
            (lead_id, sales_person_id, trigger_message_id, started_at, status)
        VALUES (%s, %s, %s, CURRENT_TIMESTAMP - INTERVAL '1 hour', 'active')
        RETURNING sequence_id
        """,
        (lead_id, user_id, f"wamid.test.{unique}"),
    ).fetchone()[0]
    conn.execute(
        """
        INSERT INTO public.whatsapp_customer_followup_stages
            (sequence_id, stage, due_at, status)
        VALUES
            (%s, 1, CURRENT_TIMESTAMP - INTERVAL '1 minute', 'pending'),
            (%s, 2, CURRENT_TIMESTAMP + INTERVAL '9 minutes', 'pending')
        """,
        (sequence_id, sequence_id),
    )
    conn.commit()
    return user_id, lead_id, sequence_id, phone


def _remove_followup_fixture(conn, fixture):
    user_id, lead_id, sequence_id, _phone = fixture
    conn.execute(
        "DELETE FROM public.whatsapp_customer_followup_stages WHERE sequence_id = %s",
        (sequence_id,),
    )
    conn.execute(
        "DELETE FROM public.whatsapp_customer_followup_sequences WHERE sequence_id = %s",
        (sequence_id,),
    )
    conn.execute(
        "DELETE FROM public.whatsapp_processed_messages WHERE lead_id = %s",
        (lead_id,),
    )
    conn.execute("DELETE FROM public.leads WHERE lead_id = %s", (lead_id,))
    conn.execute("DELETE FROM public.users WHERE user_id = %s", (user_id,))
    conn.commit()


@pytest.mark.skipif(
    not TEST_DSN,
    reason="set CONSENT_TEST_DSN to an explicitly disposable PostgreSQL DB",
)
def test_consent_migration_authorization_and_evidence(monkeypatch, request):
    parsed = urlparse(TEST_DSN)
    assert parsed.hostname in {"127.0.0.1", "localhost", "::1"}
    assert parsed.path == "/consent_migration_test_20261107_clone4"

    with psycopg.connect(TEST_DSN, autocommit=True) as conn:
        assert conn.execute(
            "SELECT version_num FROM public.alembic_version"
        ).fetchone() == ("20261107_31",)
        assert conn.execute(
            """
            SELECT column_name, is_nullable
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'whatsapp_processed_messages'
              AND column_name IN ('provider_event_at', 'ingested_at')
            ORDER BY column_name
            """
        ).fetchall() == [
            ("ingested_at", "NO"),
            ("provider_event_at", "YES"),
        ]
        assert conn.execute(
            """
            SELECT column_default
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'whatsapp_processed_messages'
              AND column_name = 'ingested_at'
            """
        ).fetchone()[0].startswith("clock_timestamp()")
        assert conn.execute(
            """
            SELECT
                pg_get_userbyid(procedure.proowner),
                EXISTS (
                    SELECT 1
                    FROM aclexplode(
                        COALESCE(
                            procedure.proacl,
                            acldefault('f', procedure.proowner)
                        )
                    ) AS privilege
                    JOIN pg_roles AS grantee
                      ON grantee.oid = privilege.grantee
                    WHERE grantee.rolname = 'consent_runtime'
                      AND privilege.privilege_type = 'EXECUTE'
                )
            FROM pg_proc AS procedure
            WHERE procedure.oid =
                'public.record_verified_whatsapp_inbound(text,text,text,text,timestamp with time zone,timestamp with time zone)'::regprocedure
            """
        ).fetchone() == ("consent_owner", True)
        classifier_cases = [
            ("text", "STOP", True),
            ("text", "QUIT", True),
            ("text", "END", True),
            ("text", "unsubscribe!!!", True),
            ("text", "CANCEL", True),
            ("text", "Please stop contacting me", True),
            ("text", "Please STOP sending these", True),
            ("text", "I want you to stop texting me", True),
            ("text", "Do not message me again", True),
            ("text", "I don't want any more messages", True),
            ("text", "Please remove me from your contact list", True),
            ("text", "Don't stop contacting me", False),
            ("text", "I don't want to stop messaging you", False),
            ("text", "Can we cancel the meeting?", False),
            ("text", "Where is the unsubscribe setting?", False),
            ("text", "Tell me how opt out works", False),
            ("text", "I was told, please stop contacting me", False),
            ("image", "STOP", False),
        ]
        for message_type, message_text, expected in classifier_cases:
            assert conn.execute(
                """
                SELECT public.is_whatsapp_opt_out_message(%s, %s)
                """,
                (message_type, message_text),
            ).fetchone() == (expected,)
        assert conn.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'whatsapp_common_auto_replies'
              AND column_name IN (
                  'sales_person_id', 'send_tracking_enabled', 'send_started_at'
              )
            ORDER BY column_name
            """
        ).fetchall() == [
            ("sales_person_id",),
            ("send_started_at",),
            ("send_tracking_enabled",),
        ]
        assert conn.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'whatsapp_common_auto_replies'
              AND column_name IN ('provider_message_id', 'accepted_at')
            ORDER BY column_name
            """
        ).fetchall() == [("accepted_at",), ("provider_message_id",)]
        assert conn.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'whatsapp_customer_followup_sequences'
              AND column_name = 'trigger_received_at'
            """
        ).fetchone() == ("trigger_received_at",)
        assert conn.execute(
            """
            SELECT indexname
            FROM pg_indexes
            WHERE schemaname = 'public'
              AND indexname = 'ix_whatsapp_customer_followup_stage_stale_claim'
            """
        ).fetchone() == (
            "ix_whatsapp_customer_followup_stage_stale_claim",
        )
        assert conn.execute(
            """
            SELECT count(*) FROM public.whatsapp_consent_campaigns
            """
        ).fetchone() == (0,)
        assert conn.execute(
            "SELECT count(*) FROM public.whatsapp_consent_requests"
        ).fetchone() == (0,)
        assert conn.execute(
            "SELECT count(*) FROM public.whatsapp_consent_events"
        ).fetchone() == (0,)
        assert conn.execute(
            """
            SELECT count(*) FROM public.whatsapp_consent_global_opt_outs
            """
        ).fetchone() == (0,)
        assert conn.execute(
            """
            SELECT count(*)
            FROM public.whatsapp_customer_followup_sequences
            WHERE campaign_id IS NULL
            """
        ).fetchone() == (0,)
        roles = conn.execute(
            """
            SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolcanlogin
            FROM pg_roles
            WHERE rolname IN ('consent_owner', 'consent_runtime')
            ORDER BY rolname
            """
        ).fetchall()
        assert roles == [
            ("consent_owner", False, False, False, False),
            ("consent_runtime", False, False, False, False),
        ]
        assert conn.execute(
            """
            SELECT has_schema_privilege('consent_owner', 'public', 'CREATE'),
                   has_schema_privilege('consent_runtime', 'public', 'CREATE')
            """
        ).fetchone() == (False, False)
        assert conn.execute(
            """
            SELECT pg_get_userbyid(c.relowner)
            FROM pg_class AS c
            WHERE c.oid =
                'public.whatsapp_consent_customer_decisions'::regclass
            """
        ).fetchone() == ("consent_owner",)
        assert conn.execute(
            """
            SELECT pg_get_userbyid(proowner)
            FROM pg_proc
            WHERE oid = 'public.accept_whatsapp_consent_request(bigint,text)'
                ::regprocedure
            """
        ).fetchone() == ("consent_owner",)
        for signature in (
            "public.set_whatsapp_consent_campaign_message_details(bigint,text,text,text,integer)",
            "public.record_whatsapp_campaign_identity_review(bigint,text,integer)",
            "public.record_whatsapp_campaign_materials_review(bigint,text,integer)",
            "public.create_whatsapp_consent_request(uuid,integer,bigint,text,text,timestamp with time zone,integer)",
            "public.decide_whatsapp_consent_request(text,text)",
        ):
            assert conn.execute(
                """
                SELECT
                    pg_get_userbyid(procedure.proowner),
                    EXISTS (
                        SELECT 1
                        FROM aclexplode(
                            COALESCE(
                                procedure.proacl,
                                acldefault('f', procedure.proowner)
                            )
                        ) AS privilege
                        WHERE privilege.grantee = 0
                          AND privilege.privilege_type = 'EXECUTE'
                    ),
                    EXISTS (
                        SELECT 1
                        FROM aclexplode(
                            COALESCE(
                                procedure.proacl,
                                acldefault('f', procedure.proowner)
                            )
                        ) AS privilege
                        JOIN pg_roles AS grantee
                          ON grantee.oid = privilege.grantee
                        WHERE grantee.rolname = 'consent_runtime'
                          AND privilege.privilege_type = 'EXECUTE'
                    )
                FROM pg_proc AS procedure
                WHERE procedure.oid = %s::regprocedure
                """,
                (signature,),
            ).fetchone() == ("consent_owner", False, True)

        conn.execute(
            """
            INSERT INTO public.users
                (user_id, first_name, email, password, user_type_id, status)
            VALUES (4, 'Migration test admin three',
                    'admin-three@example.invalid', 'synthetic-only', 1, 1)
            """
        )
        salesperson_id = conn.execute(
            "SELECT COALESCE(MAX(user_id), 0) + 100 FROM public.users"
        ).fetchone()[0]
        conn.execute(
            """
            INSERT INTO public.users
                (user_id, first_name, email, password, user_type_id, status)
            VALUES (%s, 'Assigned consent salesperson',
                    %s, 'synthetic-only', 3, 1)
            """,
            (salesperson_id, f"sales-{salesperson_id}@example.invalid"),
        )
        assert conn.execute(
            """
            SELECT public.apply_lead_canonical_phone_review(
                1, '+15550000001', '+15550000001', NULL,
                'integration-review/legacy-lead-1', 1
            )
            """
        ).fetchone() == ("verified",)
        consent_lead_id = 1
        unassigned_lead_id = conn.execute(
            "SELECT COALESCE(MAX(lead_id), 0) + 100 FROM public.leads"
        ).fetchone()[0]
        conn.execute(
            """
            INSERT INTO public.leads
                (lead_id, phone, canonical_phone, created_at, updated_at)
            VALUES (%s, '+15550000005', '+15550000005',
                    CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """,
            (unassigned_lead_id,),
        )
        conn.execute(
            """
            INSERT INTO public.lead_assignments
                (lead_id, user_id, assigned_type_id, assigned_at)
            VALUES (1, %s, 2, CURRENT_TIMESTAMP)
            """,
            (salesperson_id,),
        )

        conn.execute("SET ROLE consent_runtime")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                """
                INSERT INTO public.whatsapp_consent_campaigns
                    (campaign_key, purpose, business_display_name,
                     consent_text, consent_text_version,
                     consent_text_hash, status, created_by)
                VALUES ('forged', 'purpose', 'business', 'text', 'v1',
                        repeat('a', 64), 'draft', 1)
                """
            )

        conn.execute("SET ROLE consent_runtime")
        campaign_one = conn.execute(
            """
            SELECT public.create_whatsapp_consent_campaign(
                'integration-one',
                'One test purpose',
                'Test display name',
                'Consent wording one',
                'v1',
                1
            )
            """
        ).fetchone()[0]
        campaign_two = conn.execute(
            """
            SELECT public.create_whatsapp_consent_campaign(
                'integration-two',
                'Another test purpose',
                'Test display name',
                'Consent wording two',
                'v2',
                1
            )
            """
        ).fetchone()[0]
        for campaign_id in (campaign_one, campaign_two):
            conn.execute(
                """
                SELECT public.set_whatsapp_consent_campaign_message_details(
                    %s,
                    'Two campaign follow-up messages',
                    'Two messages: one after five minutes, one ten minutes later',
                    'Reply STOP to withdraw at any time',
                    4
                )
                """,
                (campaign_id,),
            )
            conn.execute(
                """
                SELECT public.record_whatsapp_campaign_identity_review(
                    %s, %s, 4
                )
                """,
                (campaign_id, f"identity-review/campaign-{campaign_id}"),
            )
            conn.execute(
                """
                SELECT public.record_whatsapp_campaign_materials_review(
                    %s, %s, 4
                )
                """,
                (campaign_id, f"required-review/campaign-{campaign_id}"),
            )

        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                """
                UPDATE public.whatsapp_consent_campaigns
                SET status = 'approved'
                WHERE campaign_id = %s
                """,
                (campaign_one,),
            )
        conn.execute(
            """
            SELECT public.approve_whatsapp_consent_campaign(%s, 2, %s)
            """,
            (campaign_one, "approval/wording-one"),
        )
        assert conn.execute(
            """
            SELECT public.approve_whatsapp_consent_campaign(%s, 4, %s)
            """,
            (campaign_one, "approval/campaign-one"),
        ).fetchone() == ("approved",)
        conn.execute(
            """
            SELECT public.approve_whatsapp_consent_campaign(%s, 2, %s)
            """,
            (campaign_two, "approval/wording-two"),
        )
        conn.execute(
            """
            SELECT public.approve_whatsapp_consent_campaign(%s, 4, %s)
            """,
            (campaign_two, "approval/campaign-two"),
        )

        with psycopg.connect(TEST_DSN, autocommit=True) as owner_conn:
            owner_conn.execute("SET ROLE consent_owner")
            with pytest.raises(
                psycopg.errors.RaiseException,
                match="Campaign activation is unavailable",
            ):
                owner_conn.execute(
                    """
                    UPDATE public.whatsapp_consent_campaigns
                    SET status = 'active'
                    WHERE campaign_id = %s
                    """,
                    (campaign_one,),
                )
            owner_conn.execute("RESET ROLE")

        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute(
                """
                SELECT public.approve_whatsapp_consent_campaign(
                    %s, 3, 'approval/inactive'
                )
                """,
                (campaign_two,),
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                """
                INSERT INTO public.whatsapp_consent_events
                    (lead_id, campaign_id, phone_e164,
                     consent_text_version, consent_text_hash, event_type,
                     source_type, source_reference, request_id)
                VALUES (1, %s, '15550000001', 'v1', repeat('a', 64),
                        'granted', 'customer_consent_form', 'forged', 1)
                """,
                (campaign_one,),
            )

        with psycopg.connect(TEST_DSN, autocommit=True) as owner_conn:
            owner_conn.execute("SET ROLE consent_owner")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                owner_conn.execute(
                    """
                    CREATE TABLE public.consent_owner_create_probe (
                        probe_id INTEGER
                    )
                    """
                )
            owner_conn.execute("RESET ROLE")

            owner_conn.execute("SET ROLE consent_owner")
            with pytest.raises(psycopg.errors.RaiseException):
                owner_conn.execute(
                    """
                    INSERT INTO public.whatsapp_consent_campaigns
                        (campaign_key, purpose, business_display_name,
                         consent_text, consent_text_version,
                         consent_text_hash, created_by)
                    VALUES ('bad-hash', 'purpose', 'business', 'text',
                            'v1', repeat('a', 64), 1)
                    """
                )
            owner_conn.execute("RESET ROLE")

        token = "b" * 64
        request_id = conn.execute(
            """
            SELECT public.create_whatsapp_consent_request(
                %s, %s, %s, '15550000001', %s,
                clock_timestamp() + interval '10 minutes', %s
            )
            """,
            (uuid4(), consent_lead_id, campaign_one, token, salesperson_id),
        ).fetchone()[0]
        assert conn.execute(
            """
            SELECT lead_id, campaign_id, phone_e164,
                   initiated_by_user_id, request_source,
                   extract(epoch FROM expires_at - issued_at)
            FROM public.whatsapp_consent_requests
            WHERE request_id = %s
            """,
            (request_id,),
        ).fetchone() == (
            consent_lead_id,
            campaign_one,
            "15550000001",
            salesperson_id,
            "crm_manual_link",
            pytest.approx(600, abs=1),
        )
        with pytest.raises(
            psycopg.errors.RaiseException,
            match="phone does not match the lead",
        ):
            conn.execute(
                """
                SELECT public.create_whatsapp_consent_request(
                    %s, %s, %s, '15550000002', %s,
                    clock_timestamp() + interval '10 minutes', %s
                )
                """,
                (
                    uuid4(),
                    consent_lead_id,
                    campaign_one,
                    "c" * 64,
                    salesperson_id,
                ),
            )
        with pytest.raises(
            psycopg.errors.RaiseException,
            match="assigned salesperson",
        ):
            conn.execute(
                """
                SELECT public.create_whatsapp_consent_request(
                    %s, %s, %s, '15550000005', %s,
                    clock_timestamp() + interval '10 minutes', %s
                )
                """,
                (
                    uuid4(),
                    unassigned_lead_id,
                    campaign_one,
                    "d" * 64,
                    salesperson_id,
                ),
            )

        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                """
                UPDATE public.whatsapp_consent_requests
                SET status = 'accepted', accepted_at = clock_timestamp()
                WHERE request_id = %s
                """,
                (request_id,),
            )
        conn.execute("RESET ROLE")

    barrier = Barrier(2)

    def accept_request() -> str:
        with psycopg.connect(TEST_DSN, autocommit=True) as worker:
            worker.execute("SET ROLE consent_runtime")
            barrier.wait(timeout=10)
            return worker.execute(
                """
                SELECT public.decide_whatsapp_consent_request(%s, 'accepted')
                """,
                (token, ),
            ).fetchone()[0]

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(lambda _index: accept_request(), range(2)))
    assert results == ["accepted", "already_accepted"]

    with psycopg.connect(TEST_DSN, autocommit=True) as conn:
        assert conn.execute(
            """
            SELECT count(*)
            FROM public.whatsapp_consent_events
            WHERE request_id = %s AND event_type = 'granted'
            """,
            (request_id,),
        ).fetchone() == (1,)
        assert conn.execute(
            """
            SELECT count(*)
            FROM public.whatsapp_consent_events
            WHERE lead_id = 1 AND campaign_id = %s
              AND event_type = 'granted'
              AND source_type = 'customer_consent_form'
              AND phone_e164 = '15550000001'
            """,
            (campaign_two,),
        ).fetchone() == (0,)
        assert conn.execute(
            """
            SELECT decision
            FROM public.whatsapp_consent_customer_decisions
            WHERE request_id = %s
            """,
            (request_id,),
        ).fetchone() == ("accepted",)

        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute(
                """
                DELETE FROM public.whatsapp_consent_events
                WHERE request_id = %s
                """,
                (request_id,),
            )

        expired_token = "c" * 64
        expired_request = conn.execute(
            """
            SELECT public.create_whatsapp_consent_request(
                %s, %s, %s, '15550000001', %s,
                clock_timestamp() + interval '200 milliseconds', 1
            )
            """,
            (uuid4(), consent_lead_id, campaign_one, expired_token),
        ).fetchone()[0]
        conn.execute("SELECT pg_sleep(0.3)")
        assert conn.execute(
            """
            SELECT public.accept_whatsapp_consent_request(%s, %s)
            """,
            (expired_request, expired_token),
        ).fetchone() == ("expired",)
        assert conn.execute(
            """
            SELECT status FROM public.whatsapp_consent_requests
            WHERE request_id = %s
            """,
            (expired_request,),
        ).fetchone() == ("expired",)
        assert conn.execute(
            """
            SELECT count(*) FROM public.whatsapp_consent_events
            WHERE request_id = %s
            """,
            (expired_request,),
        ).fetchone() == (0,)

        declined_token = "d" * 64
        declined_request = conn.execute(
            """
            SELECT public.create_whatsapp_consent_request(
                %s, %s, %s, '15550000001', %s,
                clock_timestamp() + interval '10 minutes', 1
            )
            """,
            (uuid4(), consent_lead_id, campaign_one, declined_token),
        ).fetchone()[0]
        assert conn.execute(
            """
            SELECT public.decide_whatsapp_consent_request(%s, 'declined')
            """,
            (declined_token,),
        ).fetchone() == ("declined",)
        assert conn.execute(
            """
            SELECT public.decide_whatsapp_consent_request(%s, 'accepted')
            """,
            (declined_token,),
        ).fetchone() == ("already_declined",)
        assert conn.execute(
            """
            SELECT count(*) FROM public.whatsapp_consent_events
            WHERE request_id = %s
            """,
            (declined_request,),
        ).fetchone() == (0,)

        rollback_token = "e" * 64
        rollback_request = conn.execute(
            """
            SELECT public.create_whatsapp_consent_request(
                %s, 1, %s, '15550000001', %s,
                clock_timestamp() + interval '10 minutes', 1
            )
            """,
            (uuid4(), campaign_one, rollback_token),
        ).fetchone()[0]
        with pytest.raises(RuntimeError, match="simulated rollback"):
            with conn.transaction():
                assert conn.execute(
                    """
                    SELECT public.decide_whatsapp_consent_request(
                        %s, 'accepted'
                    )
                    """,
                    (rollback_token,),
                ).fetchone() == ("accepted",)
                raise RuntimeError("simulated rollback")
        assert conn.execute(
            """
            SELECT status, accepted_at
            FROM public.whatsapp_consent_requests
            WHERE request_id = %s
            """,
            (rollback_request,),
        ).fetchone() == ("issued", None)
        assert conn.execute(
            """
            SELECT count(*)
            FROM public.whatsapp_consent_events
            WHERE request_id = %s
            """,
            (rollback_request,),
        ).fetchone() == (0,)
        assert conn.execute(
            """
            SELECT count(*)
            FROM public.whatsapp_consent_customer_decisions
            WHERE request_id = %s
            """,
            (rollback_request,),
        ).fetchone() == (0,)

        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute(
                """
                SELECT public.create_whatsapp_consent_staff_evidence(
                    %s, 'written_opt_in', 1, %s, '15550000001',
                    3, 'consent/records/fake.pdf', repeat('d', 64), NULL
                )
                """,
                (uuid4(), campaign_one),
            )
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute(
                """
                SELECT public.create_whatsapp_consent_staff_evidence(
                    %s, 'written_opt_in', 1, %s, '15550000001',
                    2, 'https://fake.example/record', repeat('d', 64), NULL
                )
                """,
                (uuid4(), campaign_one),
            )
        conn.execute(
            """
            SELECT public.create_whatsapp_consent_staff_evidence(
                %s, 'written_opt_in', 1, %s, '15550000001',
                2, 'consent/records/ref-1.pdf', repeat('d', 64), NULL
            )
            """,
            (uuid4(), campaign_one),
        )
        assert conn.execute(
            """
            SELECT count(*) FROM public.whatsapp_consent_events
            WHERE source_type = 'staff_recorded_written_opt_in'
            """
        ).fetchone() == (1,)

        conn.execute("SET ROLE consent_runtime")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                """
                INSERT INTO public.whatsapp_processed_messages
                    (message_id, direction, sender_e164,
                     provider_message_id, message_type,
                     message_content_sha256, opt_out_detected,
                     signature_verified)
                VALUES ('forged-stop', 'inbound', '15550000001',
                        'forged-stop', 'text', repeat('a', 64), true, true)
                """
            )
        conn.execute("RESET ROLE")

        stop_id = "wamid.integration-stop"
        assert conn.execute(
            """
            SELECT public.record_verified_whatsapp_inbound(
                %s, '15550000001', 'text', 'STOP', clock_timestamp()
            )
            """,
            (stop_id,),
        ).fetchone() == (True,)
        assert conn.execute(
            """
            SELECT public.link_verified_whatsapp_message(%s, 1)
            """,
            (stop_id,),
        ).fetchone() == (True,)
        assert conn.execute(
            """
            SELECT public.record_whatsapp_customer_stop(%s)
            """,
            (stop_id,),
        ).fetchone() == ("revoked",)
        assert conn.execute(
            """
            SELECT public.record_whatsapp_customer_stop(%s)
            """,
            (stop_id,),
        ).fetchone() == ("duplicate",)
        assert conn.execute(
            """
            SELECT count(*) FROM public.whatsapp_consent_global_opt_outs
            WHERE lead_id = 1 AND phone_e164 = '15550000001'
            """
        ).fetchone() == (1,)
        renewal_token = "f" * 64
        renewal_request_id = conn.execute(
            """
            SELECT public.create_whatsapp_consent_request(
                %s, 1, %s, '15550000001', %s,
                clock_timestamp() + interval '10 minutes', %s
            )
            """,
            (uuid4(), campaign_two, renewal_token, salesperson_id),
        ).fetchone()[0]
        assert conn.execute(
            """
            SELECT public.decide_whatsapp_consent_request(%s, 'accepted')
            """,
            (renewal_token,),
        ).fetchone() == ("accepted",)
        assert conn.execute(
            """
            SELECT count(*)
            FROM public.whatsapp_consent_events
            WHERE request_id = %s
              AND lead_id = 1
              AND campaign_id = %s
              AND phone_e164 = '15550000001'
              AND source_type = 'customer_consent_form'
              AND event_type = 'granted'
            """,
            (renewal_request_id, campaign_two),
        ).fetchone() == (1,)
        assert conn.execute(
            """
            SELECT count(*) FROM public.whatsapp_consent_global_opt_outs
            WHERE lead_id = 1 AND phone_e164 = '15550000001'
            """
        ).fetchone() == (1,)
        assert conn.execute(
            """
            SELECT count(*)
            FROM public.whatsapp_consent_events
            WHERE lead_id = 1 AND campaign_id = %s
              AND event_type = 'granted'
              AND source_type = 'customer_consent_form'
              AND phone_e164 = '15550000001'
            """,
            (campaign_one,),
        ).fetchone() == (1,)
        assert conn.execute(
            """
            SELECT count(*) FROM public.whatsapp_consent_events
            WHERE source_type = 'customer_stop'
              AND source_message_id = %s
            """,
            (stop_id,),
        ).fetchone() == (2,)

        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            conn.execute(
                """
                DELETE FROM public.whatsapp_processed_messages
                WHERE message_id = %s
                """,
                (stop_id,),
            )

        ordinary_id = "wamid.integration-not-stop"
        conn.execute(
            """
            SELECT public.record_verified_whatsapp_inbound(
                %s, '15550000001', 'text',
                'Please send the details', clock_timestamp()
            )
            """,
            (ordinary_id,),
        )
        conn.execute(
            """
            SELECT public.link_verified_whatsapp_message(%s, 1)
            """,
            (ordinary_id,),
        )
        assert conn.execute(
            """
            SELECT public.record_whatsapp_customer_stop(%s)
            """,
            (ordinary_id,),
        ).fetchone() == ("invalid_source",)

        broad_stop_id = "wamid.integration-broad-stop"
        assert conn.execute(
            """
            SELECT public.record_verified_whatsapp_inbound(
                %s, '15550000001', 'text',
                'Please stop contacting me', clock_timestamp()
            )
            """,
            (broad_stop_id,),
        ).fetchone() == (True,)
        assert conn.execute(
            """
            SELECT opt_out_detected
            FROM public.whatsapp_processed_messages
            WHERE message_id = %s
            """,
            (broad_stop_id,),
        ).fetchone() == (True,)
        assert conn.execute(
            """
            SELECT public.link_verified_whatsapp_message(%s, 1)
            """,
            (broad_stop_id,),
        ).fetchone() == (True,)
        assert conn.execute(
            """
            SELECT public.record_whatsapp_customer_stop(%s)
            """,
            (broad_stop_id,),
        ).fetchone() == ("revoked",)

        conn.execute(
            """
            INSERT INTO public.users
                (user_id, first_name, email, password, user_type_id, status)
            VALUES (5, 'Follow-up test salesperson',
                    'sales-five@example.invalid', 'synthetic-only', 3, 1)
            """
        )
        conn.execute(
            """
            INSERT INTO public.leads
                (lead_id, phone, canonical_phone, created_at, updated_at)
            VALUES
                (2, '+15550000002', '+15550000002',
                 CURRENT_TIMESTAMP, CURRENT_TIMESTAMP),
                (3, '+15550000003', '+15550000003',
                 CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """
        )
        conn.execute(
            """
            INSERT INTO public.lead_assignments
                (lead_id, user_id, assigned_type_id, assigned_at)
            VALUES (3, 5, 2, CURRENT_TIMESTAMP)
            """
        )
        stale_sequence = conn.execute(
            """
            INSERT INTO public.whatsapp_customer_followup_sequences
                (lead_id, sales_person_id, campaign_id, trigger_message_id,
                 started_at, trigger_received_at, status)
            VALUES
                (2, 5, %s, 'wamid.stale-integration',
                 CURRENT_TIMESTAMP - interval '20 minutes',
                 CURRENT_TIMESTAMP - interval '30 minutes', 'active')
            RETURNING sequence_id
            """,
            (campaign_one,),
        ).fetchone()[0]
        conn.execute(
            """
            INSERT INTO public.whatsapp_customer_followup_stages
                (sequence_id, stage, due_at, status, attempts, attempted_at)
            VALUES
                (%s, 1, CURRENT_TIMESTAMP - interval '15 minutes',
                 'processing', 1, CURRENT_TIMESTAMP - interval '10 minutes'),
                (%s, 2, CURRENT_TIMESTAMP - interval '5 minutes',
                 'pending', 0, NULL)
            """,
            (stale_sequence, stale_sequence),
        )

        import backend.whatsapp_customer_followups as followups

        worker_url = make_url(TEST_DSN)
        if worker_url.drivername in {"postgres", "postgresql"}:
            worker_url = worker_url.set(drivername="postgresql+psycopg")
        worker_engine = create_engine(worker_url)
        request.addfinalizer(worker_engine.dispose)
        monkeypatch.setattr(followups, "engine", worker_engine)

        assert followups._recover_stale_claims() == 1
        assert conn.execute(
            """
            SELECT status
            FROM public.whatsapp_customer_followup_stages
            WHERE sequence_id = %s AND stage = 1
            """,
            (stale_sequence,),
        ).fetchone() == ("unknown",)
        assert conn.execute(
            """
            SELECT status
            FROM public.whatsapp_customer_followup_stages
            WHERE sequence_id = %s AND stage = 2
            """,
            (stale_sequence,),
        ).fetchone() == ("cancelled",)
        assert conn.execute(
            """
            SELECT status
            FROM public.whatsapp_customer_followup_sequences
            WHERE sequence_id = %s
            """,
            (stale_sequence,),
        ).fetchone() == ("completed",)

        claim_sequence = conn.execute(
            """
            INSERT INTO public.whatsapp_customer_followup_sequences
                (lead_id, sales_person_id, campaign_id, trigger_message_id,
                 started_at, trigger_received_at, status)
            VALUES
                (3, 5, %s, 'wamid.concurrent-claim',
                 CURRENT_TIMESTAMP - interval '10 minutes',
                 CURRENT_TIMESTAMP - interval '15 minutes', 'active')
            RETURNING sequence_id
            """,
            (campaign_one,),
        ).fetchone()[0]
        conn.execute(
            """
            INSERT INTO public.whatsapp_customer_followup_stages
                (sequence_id, stage, due_at, status)
            VALUES (%s, 1, CURRENT_TIMESTAMP - interval '1 minute', 'pending')
            """,
            (claim_sequence,),
        )
        barrier = Barrier(2)

        def claim_due_stage():
            barrier.wait(timeout=10)
            return followups._claim_due_stage(3)

        with ThreadPoolExecutor(max_workers=2) as pool:
            claims = list(pool.map(lambda _index: claim_due_stage(), range(2)))
        assert sum(claim is not None for claim in claims) == 1
        assert conn.execute(
            """
            SELECT status, attempts
            FROM public.whatsapp_customer_followup_stages
            WHERE sequence_id = %s AND stage = 1
            """,
            (claim_sequence,),
        ).fetchone() == ("processing", 1)


@pytest.mark.skipif(
    not TEST_DSN,
    reason="set CONSENT_TEST_DSN to an explicitly disposable PostgreSQL DB",
)
def test_postgres_initial_reply_claim_and_reconciliation_are_concurrent_safe():
    parsed = urlparse(TEST_DSN)
    assert parsed.hostname in {"127.0.0.1", "localhost", "::1"}
    assert parsed.path == "/consent_migration_test_20261107_clone4"

    from backend.whatsapp_reply_reconciliation import (
        reconcile_initial_reply,
    )
    from backend.whatsapp_webhook import _claim_common_reply

    phone = f"1555{uuid4().int % 10**10:010d}"
    inbound_id = f"wamid.reconcile-{uuid4().hex}"
    provider_id = f"wamid.accepted-{uuid4().hex}"
    with psycopg.connect(TEST_DSN, autocommit=True) as conn:
        seller_id = conn.execute(
            "SELECT COALESCE(MAX(user_id), 0) + 1 FROM public.users"
        ).fetchone()[0]
        lead_id = conn.execute(
            "SELECT COALESCE(MAX(lead_id), 0) + 1 FROM public.leads"
        ).fetchone()[0]
        conn.execute(
            """
            INSERT INTO public.users
                (user_id, first_name, email, password, user_type_id, status)
            VALUES (
                %s, 'Reconciliation test salesperson', %s,
                'synthetic-only', 3, 1
            )
            """,
            (seller_id, f"{uuid4().hex}@example.invalid"),
        )
        conn.execute(
            """
            INSERT INTO public.leads
                (lead_id, phone, canonical_phone, created_at, updated_at)
            VALUES (%s, %s, %s, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """,
            (lead_id, f"+{phone}", f"+{phone}"),
        )

        duplicate_barrier = Barrier(2)

        def claim_duplicate_inbound():
            with psycopg.connect(TEST_DSN, autocommit=True) as worker:
                duplicate_barrier.wait(timeout=10)
                return worker.execute(
                    """
                    SELECT public.record_verified_whatsapp_inbound(
                        %s, %s, 'text', 'Hello', clock_timestamp()
                    )
                    """,
                    (inbound_id, phone),
                ).fetchone()[0]

        with ThreadPoolExecutor(max_workers=2) as pool:
            duplicate_results = list(
                pool.map(lambda _index: claim_duplicate_inbound(), range(2))
            )
        assert sorted(duplicate_results) == [False, True]
        assert conn.execute(
            "SELECT public.link_verified_whatsapp_message(%s, %s)",
            (inbound_id, lead_id),
        ).fetchone() == (True,)

        concurrent_stop_id = f"wamid.concurrent-stop-{uuid4().hex}"
        stop_barrier = Barrier(2)

        def claim_duplicate_stop():
            with psycopg.connect(TEST_DSN) as worker:
                stop_barrier.wait(timeout=10)
                with worker.transaction():
                    recorded = worker.execute(
                        """
                        SELECT public.record_verified_whatsapp_inbound(
                            %s, %s, 'text',
                            'Please stop contacting me', clock_timestamp()
                        )
                        """,
                        (concurrent_stop_id, phone),
                    ).fetchone()[0]
                    worker.execute(
                        """
                        SELECT public.link_verified_whatsapp_message(%s, %s)
                        """,
                        (concurrent_stop_id, lead_id),
                    )
                    stopped = worker.execute(
                        """
                        SELECT public.record_whatsapp_customer_stop(%s)
                        """,
                        (concurrent_stop_id,),
                    ).fetchone()[0]
                    return recorded, stopped

        with ThreadPoolExecutor(max_workers=2) as pool:
            stop_results = list(
                pool.map(lambda _index: claim_duplicate_stop(), range(2))
            )
        assert sorted(recorded for recorded, _stopped in stop_results) == [
            False,
            True,
        ]
        assert sorted(stopped for _recorded, stopped in stop_results) == [
            "duplicate",
            "revoked",
        ]
        assert conn.execute(
            """
            SELECT count(*)
            FROM public.whatsapp_consent_global_opt_outs
            WHERE source_message_id = %s
            """,
            (concurrent_stop_id,),
        ).fetchone() == (1,)

        claim_barrier = Barrier(2)

        def claim_conversation():
            with psycopg.connect(TEST_DSN, autocommit=True) as worker:
                claim_barrier.wait(timeout=10)
                with worker.cursor() as cursor:
                    return _claim_common_reply(
                        cursor, lead_id, seller_id, inbound_id
                    )

        with ThreadPoolExecutor(max_workers=2) as pool:
            claims = list(
                pool.map(lambda _index: claim_conversation(), range(2))
            )
        assert sum(claims) == 1

        conn.execute(
            """
            UPDATE public.whatsapp_common_auto_replies
            SET send_started_at =
                    clock_timestamp() - INTERVAL '1 second',
                status = 'unknown',
                provider_message_id = %s,
                accepted_at = clock_timestamp()
            WHERE lead_id = %s
            """,
            (provider_id, lead_id),
        )

        rollback_lead_id = conn.execute(
            "SELECT COALESCE(MAX(lead_id), 0) + 1 FROM public.leads"
        ).fetchone()[0]
        rollback_phone = f"+1555{uuid4().int % 10**10:010d}"
        conn.execute(
            """
            INSERT INTO public.leads
                (lead_id, phone, canonical_phone, created_at, updated_at)
            VALUES (%s, %s, %s, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """,
            (
                rollback_lead_id,
                rollback_phone,
                rollback_phone,
            ),
        )
        rollback_phone = conn.execute(
            "SELECT phone FROM public.leads WHERE lead_id = %s",
            (rollback_lead_id,),
        ).fetchone()[0].lstrip("+")
        rollback_inbound_id = f"wamid.rollback-{uuid4().hex}"
        assert conn.execute(
            """
            SELECT public.record_verified_whatsapp_inbound(
                %s, %s, 'text', 'Hello', clock_timestamp()
            )
            """,
            (rollback_inbound_id, rollback_phone),
        ).fetchone() == (True,)
        assert conn.execute(
            "SELECT public.link_verified_whatsapp_message(%s, %s)",
            (rollback_inbound_id, rollback_lead_id),
        ).fetchone() == (True,)
        with pytest.raises(RuntimeError, match="simulated rollback"):
            with conn.transaction():
                conn.execute(
                    """
                    INSERT INTO public.whatsapp_common_auto_replies
                        (lead_id, inbound_message_id, sales_person_id,
                         send_tracking_enabled, status)
                    VALUES (%s, %s, %s, true, 'processing')
                    """,
                    (rollback_lead_id, rollback_inbound_id, seller_id),
                )
                raise RuntimeError("simulated rollback")
        assert conn.execute(
            """
            SELECT count(*) FROM public.whatsapp_common_auto_replies
            WHERE lead_id = %s
            """,
            (rollback_lead_id,),
        ).fetchone() == (0,)

        duplicate_provider_lead = conn.execute(
            "SELECT COALESCE(MAX(lead_id), 0) + 1 FROM public.leads"
        ).fetchone()[0]
        duplicate_provider_phone = f"1555{uuid4().int % 10**10:010d}"
        duplicate_inbound_id = f"wamid.inbound-{uuid4().hex}"
        conn.execute(
            """
            INSERT INTO public.leads
                (lead_id, phone, canonical_phone, created_at, updated_at)
            VALUES (%s, %s, %s, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """,
            (
                duplicate_provider_lead,
                f"+{duplicate_provider_phone}",
                f"+{duplicate_provider_phone}",
            ),
        )
        conn.execute(
            """
            SELECT public.record_verified_whatsapp_inbound(
                %s, %s, 'text', 'Hello', clock_timestamp()
            )
            """,
            (duplicate_inbound_id, duplicate_provider_phone),
        )
        conn.execute(
            "SELECT public.link_verified_whatsapp_message(%s, %s)",
            (duplicate_inbound_id, duplicate_provider_lead),
        )
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute(
                """
                INSERT INTO public.whatsapp_common_auto_replies
                    (lead_id, inbound_message_id, sales_person_id,
                     send_tracking_enabled, send_started_at, status,
                     provider_message_id, accepted_at)
                VALUES (%s, %s, %s, true, clock_timestamp(), 'unknown',
                        %s, clock_timestamp())
                """,
                (
                    duplicate_provider_lead,
                    duplicate_inbound_id,
                    seller_id,
                    provider_id,
                ),
            )

    reconcile_barrier = Barrier(2)

    def reconcile_concurrently():
        with psycopg.connect(TEST_DSN) as worker:
            reconcile_barrier.wait(timeout=10)
            return reconcile_initial_reply(worker, lead_id)

    with ThreadPoolExecutor(max_workers=2) as pool:
        reconciliation_results = list(
            pool.map(lambda _index: reconcile_concurrently(), range(2))
        )
    assert sorted(reconciliation_results) == [
        "already_reconciled",
        "reconciled",
    ]

    with psycopg.connect(TEST_DSN, autocommit=True) as conn:
        assert conn.execute(
            """
            SELECT status, provider_message_id,
                   accepted_at IS NOT NULL,
                   send_started_at IS NOT NULL,
                   sales_person_id
            FROM public.whatsapp_common_auto_replies
            WHERE lead_id = %s
            """,
            (lead_id,),
        ).fetchone() == (
            "replied",
            provider_id,
            True,
            True,
            seller_id,
        )
        assert conn.execute(
            """
            SELECT count(*)
            FROM public.lead_messages
            WHERE message_lead_id = %s
              AND message_sales_person_id = %s
              AND messages LIKE '[[crm-sales-person-outgoing-v1]]%%'
            """,
            (lead_id, seller_id),
        ).fetchone() == (1,)


@pytest.mark.skipif(
    not TEST_DSN,
    reason="set CONSENT_TEST_DSN to an explicitly disposable PostgreSQL DB",
)
def test_inbound_event_and_followup_cancellation_rollback_together():
    from backend.whatsapp_webhook import (
        _cancel_customer_followups,
        _claim_incoming_message,
    )

    parsed = urlparse(TEST_DSN)
    assert parsed.hostname in {"127.0.0.1", "localhost", "::1"}
    assert parsed.path == "/consent_migration_test_20261107_clone4"

    with psycopg.connect(TEST_DSN) as conn:
        fixture = _insert_followup_fixture(conn)
        _user_id, lead_id, sequence_id, phone = fixture
        message_id = f"wamid.rollback-{uuid4().hex}"
        event_at = datetime.now(timezone.utc)
        try:
            with pytest.raises(RuntimeError, match="force rollback"):
                with conn.transaction():
                    with conn.cursor() as cursor:
                        cursor.execute(
                            """
                            SELECT lead_id FROM public.leads
                            WHERE lead_id = %(lead_id)s FOR UPDATE
                            """,
                            {"lead_id": lead_id},
                        )
                        assert _claim_incoming_message(
                            cursor,
                            message_id,
                            event_at,
                            event_at,
                            sender_e164=phone,
                            message_type="text",
                            message_text="Synthetic test reply",
                        )
                        cursor.execute(
                            """
                            SELECT public.link_verified_whatsapp_message(
                                %(message_id)s, %(lead_id)s
                            )
                            """,
                            {"message_id": message_id, "lead_id": lead_id},
                        )
                        assert cursor.fetchone() == (True,)
                        _cancel_customer_followups(
                            cursor,
                            lead_id,
                            event_at,
                        )
                        raise RuntimeError("force rollback")

            assert conn.execute(
                """
                SELECT count(*)
                FROM public.whatsapp_processed_messages
                WHERE message_id = %s
                """,
                (message_id,),
            ).fetchone() == (0,)
            assert conn.execute(
                """
                SELECT sequence.status, array_agg(stage.status ORDER BY stage.stage)
                FROM public.whatsapp_customer_followup_sequences AS sequence
                JOIN public.whatsapp_customer_followup_stages AS stage
                  ON stage.sequence_id = sequence.sequence_id
                WHERE sequence.sequence_id = %s
                GROUP BY sequence.status
                """,
                (sequence_id,),
            ).fetchone() == ("active", ["pending", "pending"])
        finally:
            _remove_followup_fixture(conn, fixture)


@pytest.mark.skipif(
    not TEST_DSN,
    reason="set CONSENT_TEST_DSN to an explicitly disposable PostgreSQL DB",
)
def test_followup_claim_waiting_on_lead_lock_observes_reply_cancellation(
    monkeypatch,
):
    import backend.whatsapp_customer_followups as followups
    from backend.whatsapp_webhook import _cancel_customer_followups

    parsed = urlparse(TEST_DSN)
    assert parsed.hostname in {"127.0.0.1", "localhost", "::1"}
    assert parsed.path == "/consent_migration_test_20261107_clone4"

    url = make_url(TEST_DSN)
    if url.drivername in {"postgres", "postgresql"}:
        url = url.set(drivername="postgresql+psycopg")
    application_name = f"followup-test-{uuid4().hex[:12]}"
    worker_engine = create_engine(
        url,
        connect_args={"application_name": application_name},
    )
    lead_lock_query_started = Event()

    @event.listens_for(worker_engine, "before_cursor_execute")
    def signal_lead_lock_query(
        _connection, _cursor, statement, _parameters, _context, _executemany
    ):
        if "FROM public.leads" in statement and "FOR UPDATE" in statement:
            lead_lock_query_started.set()

    monkeypatch.setattr(followups, "engine", worker_engine)
    with psycopg.connect(TEST_DSN) as conn:
        fixture = _insert_followup_fixture(conn)
        _user_id, lead_id, sequence_id, _phone = fixture
        started = Event()
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                with conn.transaction():
                    with conn.cursor() as cursor:
                        cursor.execute(
                            """
                            SELECT lead_id FROM public.leads
                            WHERE lead_id = %s FOR UPDATE
                            """,
                            (lead_id,),
                        )

                        def claim():
                            started.set()
                            return followups._claim_due_stage(lead_id)

                        future = pool.submit(claim)
                        assert started.wait(timeout=10)
                        assert lead_lock_query_started.wait(timeout=10)
                        deadline = time.monotonic() + 10
                        with psycopg.connect(
                            TEST_DSN, autocommit=True
                        ) as observer:
                            while time.monotonic() < deadline:
                                activity = observer.execute(
                                    """
                                    SELECT wait_event_type, query
                                    FROM pg_stat_activity
                                    WHERE application_name = %s
                                    """,
                                    (application_name,),
                                ).fetchall()
                                waiting = any(
                                    event_type == "Lock"
                                    and "FROM public.leads" in query
                                    and "FOR UPDATE" in query
                                    for event_type, query in activity
                                )
                                if waiting:
                                    break
                                time.sleep(0.02)
                        future_state = (
                            future.done(),
                            repr(future.exception()) if future.done() else None,
                        )
                        assert waiting, (
                            f"worker activity: {activity!r}; "
                            f"future state: {future_state!r}"
                        )
                        _cancel_customer_followups(
                            cursor,
                            lead_id,
                            datetime.now(timezone.utc),
                        )
                assert future.result(timeout=15) is None

            assert conn.execute(
                """
                SELECT sequence.status, array_agg(stage.status ORDER BY stage.stage)
                FROM public.whatsapp_customer_followup_sequences AS sequence
                JOIN public.whatsapp_customer_followup_stages AS stage
                  ON stage.sequence_id = sequence.sequence_id
                WHERE sequence.sequence_id = %s
                GROUP BY sequence.status
                """,
                (sequence_id,),
            ).fetchone() == ("cancelled", ["cancelled", "cancelled"])
        finally:
            _remove_followup_fixture(conn, fixture)
            worker_engine.dispose()
