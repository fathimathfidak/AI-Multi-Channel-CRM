import os
from urllib.parse import urlparse
from uuid import uuid4

import psycopg
import pytest


TEST_DSN = os.getenv("LEGACY_PHONE_TEST_DSN")


@pytest.mark.skipif(
    not TEST_DSN,
    reason=(
        "set LEGACY_PHONE_TEST_DSN to an explicitly disposable "
        "legacy_phone_migration_test PostgreSQL 16 database"
    ),
)
def test_legacy_phone_review_security_backfill_and_message_reconciliation():
    parsed = urlparse(TEST_DSN)
    assert parsed.hostname in {"127.0.0.1", "localhost", "::1"}
    assert parsed.path == "/legacy_phone_migration_test"

    run_id = uuid4().hex
    with psycopg.connect(TEST_DSN) as connection:
        try:
            assert connection.execute(
                "SHOW server_version_num"
            ).fetchone()[0].startswith("16")
            assert connection.execute(
                "SELECT version_num FROM public.alembic_version"
            ).fetchone() == ("20261102_27",)

            trigger_acl = connection.execute(
                """
                SELECT pg_get_userbyid(proowner),
                       prosecdef,
                       EXISTS (
                           SELECT 1
                           FROM aclexplode(
                               COALESCE(proacl, acldefault('f', proowner))
                           ) AS privilege
                           WHERE privilege.grantee = 0
                             AND privilege.privilege_type = 'EXECUTE'
                       )
                FROM pg_proc
                WHERE oid =
                    'public.enforce_lead_canonical_phone()'::regprocedure
                """
            ).fetchone()
            assert trigger_acl == ("consent_owner", True, False)

            apply_acl = connection.execute(
                """
                SELECT pg_get_userbyid(proowner),
                       prosecdef,
                       has_function_privilege(
                           'consent_runtime',
                           'public.apply_lead_canonical_phone_review'
                           '(integer,text,text,text,text,integer)',
                           'EXECUTE'
                       ),
                       EXISTS (
                           SELECT 1
                           FROM aclexplode(
                               COALESCE(proacl, acldefault('f', proowner))
                           ) AS privilege
                           WHERE privilege.grantee = 0
                             AND privilege.privilege_type = 'EXECUTE'
                       )
                FROM pg_proc
                WHERE oid =
                    'public.apply_lead_canonical_phone_review'
                    '(integer,text,text,text,text,integer)'::regprocedure
                """
            ).fetchone()
            assert apply_acl == ("consent_owner", True, True, False)

            constraint = connection.execute(
                """
                SELECT pg_get_expr(conbin, conrelid)
                FROM pg_constraint
                WHERE conrelid = 'public.leads'::regclass
                  AND conname = 'ck_leads_canonical_phone_e164_syntax'
                """
            ).fetchone()
            assert constraint is not None
            assert "canonical_phone IS NULL" in constraint[0]

            acceptance_definition = connection.execute(
                """
                SELECT pg_get_functiondef(
                    'public.accept_whatsapp_consent_request(bigint,text)'
                    ::regprocedure
                )
                """
            ).fetchone()[0]
            assert "lead.canonical_phone" in acceptance_definition
            assert "phone_mismatch" in acceptance_definition

            actor_id = connection.execute(
                """
                INSERT INTO public.users
                    (first_name, email, password, user_type_id, status)
                VALUES (%s, %s, 'synthetic-only', 1, 1)
                RETURNING user_id
                """,
                (f"Legacy review {run_id}", f"review-{run_id}@example.invalid"),
            ).fetchone()[0]
            lead_id = connection.execute(
                """
                INSERT INTO public.leads (name, phone, canonical_phone)
                VALUES (%s, '020 7946 0018', NULL)
                RETURNING lead_id
                """,
                (f"Legacy phone {run_id}",),
            ).fetchone()[0]

            review_parameters = (
                lead_id,
                "020 7946 0018",
                "+442079460018",
                "GB",
                f"identity-review/{run_id}",
                actor_id,
            )
            assert connection.execute(
                """
                SELECT public.apply_lead_canonical_phone_review(
                    %s, %s, %s, %s, %s, %s
                )
                """,
                review_parameters,
            ).fetchone() == ("verified",)
            assert connection.execute(
                """
                SELECT phone, canonical_phone
                FROM public.leads
                WHERE lead_id = %s
                """,
                (lead_id,),
            ).fetchone() == ("020 7946 0018", "+442079460018")
            assert connection.execute(
                """
                SELECT count(*)
                FROM public.lead_phone_identity_reviews
                WHERE lead_id = %s
                  AND phone_snapshot = '020 7946 0018'
                  AND verified_region = 'GB'
                  AND reviewer_user_id = %s
                """,
                (lead_id, actor_id),
            ).fetchone() == (1,)
            assert connection.execute(
                """
                SELECT public.apply_lead_canonical_phone_review(
                    %s, %s, %s, %s, %s, %s
                )
                """,
                review_parameters,
            ).fetchone() == ("already_verified",)

            with pytest.raises(psycopg.Error):
                with connection.transaction():
                    connection.execute(
                        """
                        UPDATE public.leads
                        SET canonical_phone = '+14155552671'
                        WHERE lead_id = %s
                        """,
                        (lead_id,),
                    )

            duplicate_lead_id = connection.execute(
                """
                INSERT INTO public.leads (name, phone, canonical_phone)
                VALUES (%s, '020-7946-0018', NULL)
                RETURNING lead_id
                """,
                (f"Duplicate legacy phone {run_id}",),
            ).fetchone()[0]
            with pytest.raises(psycopg.errors.UniqueViolation):
                with connection.transaction():
                    connection.execute(
                        """
                        SELECT public.apply_lead_canonical_phone_review(
                            %s, %s, %s, %s, %s, %s
                        )
                        """,
                        (
                            duplicate_lead_id,
                            "020-7946-0018",
                            "+442079460018",
                            "GB",
                            f"identity-review/{run_id}-duplicate",
                            actor_id,
                        ),
                    )
            assert connection.execute(
                """
                SELECT canonical_phone
                FROM public.leads
                WHERE lead_id = %s
                """,
                (duplicate_lead_id,),
            ).fetchone() == (None,)

            message_id = f"wamid.synthetic.{run_id}"
            assert connection.execute(
                """
                SELECT public.record_verified_whatsapp_inbound(
                    %s, %s, 'text', 'STOP',
                    clock_timestamp(), clock_timestamp()
                )
                """,
                (message_id, "442079460018"),
            ).fetchone() == (True,)
            assert connection.execute(
                """
                SELECT public.reconcile_verified_whatsapp_message(
                    %s, %s, %s, %s
                )
                """,
                (
                    message_id,
                    lead_id,
                    f"identity-review/{run_id}-message",
                    actor_id,
                ),
            ).fetchone() == ("reconciled",)
            assert connection.execute(
                """
                SELECT lead_id, signature_verified
                FROM public.whatsapp_processed_messages
                WHERE message_id = %s
                """,
                (message_id,),
            ).fetchone() == (lead_id, True)
            assert connection.execute(
                """
                SELECT count(*)
                FROM public.whatsapp_consent_global_opt_outs
                WHERE source_message_id = %s
                  AND lead_id = %s
                  AND phone_e164 = '442079460018'
                """,
                (message_id, lead_id),
            ).fetchone() == (1,)
        finally:
            connection.rollback()
