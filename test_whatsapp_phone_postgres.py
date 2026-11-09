import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from urllib.parse import urlparse
from uuid import uuid4

import psycopg
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from backend.whatsapp_phone import canonicalize_phone


TEST_DSN = os.getenv("LEAD_PHONE_TEST_DSN")


@pytest.mark.skipif(
    not TEST_DSN,
    reason="set LEAD_PHONE_TEST_DSN to an explicitly disposable PostgreSQL DB",
)
def test_canonical_phone_migration_constraints_and_concurrent_uniqueness():
    parsed = urlparse(TEST_DSN)
    assert parsed.hostname in {"127.0.0.1", "localhost", "::1"}
    assert parsed.path == "/lead_phone_migration_test"

    run_id = uuid4().hex
    name_prefix = f"synthetic phone test {run_id}:"
    base_canonical = canonicalize_phone("+1 415 555 2671")
    equivalent_canonical = canonicalize_phone("+14155552671")
    concurrent_canonical = canonicalize_phone("+14155552674")
    assert base_canonical is not None
    assert equivalent_canonical == base_canonical
    assert concurrent_canonical is not None

    sqlalchemy_dsn = TEST_DSN.replace(
        "postgresql://",
        "postgresql+psycopg://",
        1,
    )
    engine = create_engine(sqlalchemy_dsn)
    try:
        with psycopg.connect(TEST_DSN) as connection:
            assert connection.execute(
                "SELECT version_num FROM public.alembic_version"
            ).fetchone() == ("20261102_26",)
            assert connection.execute(
                """
                SELECT phone, canonical_phone
                FROM public.leads
                WHERE name = 'synthetic legacy phone test'
                """
            ).fetchone() == ("919876543210", None)
            assert connection.execute(
                """
                SELECT count(*)
                FROM public.leads
                WHERE phone = '919876543210'
                  AND canonical_phone IS NULL
                  AND name IN (
                      'synthetic legacy phone test',
                      'synthetic duplicate legacy one',
                      'synthetic duplicate legacy two'
                  )
                """
            ).fetchone() == (3,)
            assert connection.execute(
                """
                SELECT indexdef
                FROM pg_indexes
                WHERE schemaname = 'public'
                  AND indexname = 'uq_leads_canonical_phone'
                """
            ).fetchone()[0].startswith(
                "CREATE UNIQUE INDEX uq_leads_canonical_phone"
            )
            assert connection.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM pg_trigger
                    WHERE tgname = 'trg_leads_canonical_phone_required'
                      AND NOT tgisinternal
                )
                """
            ).fetchone() == (True,)

        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO public.leads (name, phone, canonical_phone)
                    VALUES (:name, :phone, :canonical)
                    """
                ),
                {
                    "name": f"{name_prefix}canonical",
                    "phone": base_canonical,
                    "canonical": base_canonical,
                },
            )
            for suffix in ("null one", "null two"):
                connection.execute(
                    text(
                        """
                        INSERT INTO public.leads (name, phone, canonical_phone)
                        VALUES (:name, NULL, NULL)
                        """
                    ),
                    {"name": f"{name_prefix}{suffix}"},
                )

        with psycopg.connect(TEST_DSN) as connection:
            assert connection.execute(
                """
                SELECT count(*)
                FROM public.leads
                WHERE name LIKE %s AND canonical_phone IS NULL
                """,
                (name_prefix + "%",),
            ).fetchone() == (2,)

        with pytest.raises(IntegrityError):
            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        INSERT INTO public.leads (name, phone, canonical_phone)
                        VALUES (:name, :phone, :canonical)
                        """
                    ),
                    {
                        "name": f"{name_prefix}equivalent duplicate",
                        "phone": equivalent_canonical,
                        "canonical": equivalent_canonical,
                    },
                )

        with psycopg.connect(TEST_DSN) as connection:
            assert connection.execute(
                """
                SELECT count(*)
                FROM public.leads
                WHERE canonical_phone = %s
                  AND name LIKE %s
                """,
                (base_canonical, name_prefix + "%"),
            ).fetchone() == (1,)

        for suffix, phone, canonical in (
            ("missing canonical", "+14155552672", None),
            ("mismatched canonical", "+14155552672", "+14155552673"),
            ("invalid E164", "+01234567890", "+01234567890"),
        ):
            with pytest.raises(DBAPIError):
                with engine.begin() as connection:
                    connection.execute(
                        text(
                            """
                            INSERT INTO public.leads
                                (name, phone, canonical_phone)
                            VALUES (:name, :phone, :canonical)
                            """
                        ),
                        {
                            "name": f"{name_prefix}{suffix}",
                            "phone": phone,
                            "canonical": canonical,
                        },
                    )

        barrier = Barrier(2)

        def insert_concurrent_duplicate(index: int) -> str:
            try:
                with engine.begin() as connection:
                    barrier.wait(timeout=10)
                    connection.execute(
                        text(
                            """
                            INSERT INTO public.leads
                                (name, phone, canonical_phone)
                            VALUES (:name, :phone, :canonical)
                            """
                        ),
                        {
                            "name": f"{name_prefix}concurrent {index}",
                            "phone": concurrent_canonical,
                            "canonical": concurrent_canonical,
                        },
                    )
            except IntegrityError:
                return "duplicate"
            return "inserted"

        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(
                executor.map(insert_concurrent_duplicate, (1, 2))
            )

        assert sorted(outcomes) == ["duplicate", "inserted"]

        with psycopg.connect(TEST_DSN) as connection:
            assert connection.execute(
                """
                SELECT count(*)
                FROM public.leads
                WHERE canonical_phone = %s
                  AND name LIKE %s
                """,
                (concurrent_canonical, name_prefix + "%"),
            ).fetchone() == (1,)
    finally:
        with engine.begin() as connection:
            connection.execute(
                text("DELETE FROM public.leads WHERE name LIKE :prefix"),
                {"prefix": name_prefix + "%"},
            )
        engine.dispose()
