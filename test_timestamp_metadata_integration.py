"""PostgreSQL integration coverage for migration 44.

Set TIMESTAMP_METADATA_TEST_DATABASE_URL to an empty, disposable database
whose name ends in ``_timestamp_test`` to run this test. All DDL and data
changes are enclosed in one transaction and rolled back.
"""

from datetime import datetime
import importlib.util
import os
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from backend.date_time import opt_in_utc_timestamp_metadata


MIGRATION_PATH = (
    Path(__file__).parent
    / "backend"
    / "alembic"
    / "versions"
    / "20261130_44_timestamp_metadata.py"
)
MIGRATION_SPEC = importlib.util.spec_from_file_location(
    "timestamp_metadata_migration_44",
    MIGRATION_PATH,
)
assert MIGRATION_SPEC is not None
assert MIGRATION_SPEC.loader is not None
MIGRATION = importlib.util.module_from_spec(MIGRATION_SPEC)
MIGRATION_SPEC.loader.exec_module(MIGRATION)


def test_migration_preserves_legacy_writes_and_marks_only_opted_in_utc():
    database_url = os.getenv("TIMESTAMP_METADATA_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("No disposable timestamp integration database configured")

    parsed_url = make_url(database_url)
    if not parsed_url.database or not parsed_url.database.endswith(
        "_timestamp_test"
    ):
        pytest.fail(
            "The timestamp integration database name must end in "
            "'_timestamp_test'."
        )

    engine = create_engine(database_url)
    connection = engine.connect()
    transaction = connection.begin()
    try:
        existing_tables = connection.execute(
            text(
                """
                SELECT c.relname
                FROM pg_class AS c
                JOIN pg_namespace AS n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public'
                  AND c.relkind IN ('r', 'p')
                """
            )
        ).scalars().all()
        if existing_tables:
            pytest.fail(
                "The timestamp integration database must have no public "
                f"tables; found {existing_tables!r}."
            )

        connection.execute(
            text(
                """
                CREATE TABLE public.timestamp_metadata_test_records (
                    id INTEGER PRIMARY KEY,
                    created_at TIMESTAMP WITHOUT TIME ZONE
                        DEFAULT CURRENT_TIMESTAMP,
                    payload TEXT
                )
                """
            )
        )
        historical_time = datetime(2026, 1, 2, 3, 4, 5)
        connection.execute(
            text(
                """
                INSERT INTO public.timestamp_metadata_test_records
                    (id, created_at, payload)
                VALUES (1, :created_at, 'historical')
                """
            ),
            {"created_at": historical_time},
        )

        with Operations.context(MigrationContext.configure(connection)):
            MIGRATION.upgrade()

        connection.exec_driver_sql(
            "SET crm.timestamp_convention = 'utc-v1'"
        )

        def has_marker(record_id: int) -> bool:
            return bool(
                connection.execute(
                    text(
                        """
                        SELECT EXISTS (
                            SELECT 1
                            FROM public.crm_timestamp_metadata
                            WHERE entity_name =
                                'public.timestamp_metadata_test_records'
                              AND record_id = :record_id
                              AND field_name = 'created_at'
                              AND convention = 'utc-v1'
                        )
                        """
                    ),
                    {"record_id": str(record_id)},
                ).scalar_one()
            )

        default_expression = connection.execute(
            text(
                """
                SELECT column_default
                FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name = 'timestamp_metadata_test_records'
                  AND column_name = 'created_at'
                """
            )
        ).scalar_one()
        assert "CURRENT_TIMESTAMP" in default_expression.upper()
        assert "TIMEZONE" not in default_expression.upper()

        assert not has_marker(1)
        connection.execute(
            text(
                """
                INSERT INTO public.timestamp_metadata_test_records
                    (id, created_at, payload)
                VALUES (2, :created_at, 'legacy insert')
                """
            ),
            {"created_at": historical_time},
        )
        assert not has_marker(2)

        opt_in_utc_timestamp_metadata(connection)
        connection.execute(
            text(
                """
                INSERT INTO public.timestamp_metadata_test_records
                    (id, created_at, payload)
                VALUES (3, :created_at, 'UTC insert')
                """
            ),
            {"created_at": datetime(2026, 1, 2, 3, 4, 5)},
        )
        assert has_marker(3)

        connection.exec_driver_sql(
            "SET LOCAL crm.timestamp_convention = ''"
        )
        connection.execute(
            text(
                """
                UPDATE public.timestamp_metadata_test_records
                SET payload = 'unrelated update'
                WHERE id = 3
                """
            )
        )
        assert has_marker(3)

        connection.execute(
            text(
                """
                UPDATE public.timestamp_metadata_test_records
                SET created_at = :created_at
                WHERE id = 3
                """
            ),
            {"created_at": datetime(2026, 2, 3, 4, 5, 6)},
        )
        assert not has_marker(3)

        opt_in_utc_timestamp_metadata(connection)
        connection.execute(
            text(
                """
                UPDATE public.timestamp_metadata_test_records
                SET created_at = :created_at
                WHERE id = 3
                """
            ),
            {"created_at": datetime(2026, 3, 4, 5, 6, 7)},
        )
        assert has_marker(3)

        connection.execute(
            text(
                """
                UPDATE public.timestamp_metadata_test_records
                SET created_at = NULL
                WHERE id = 3
                """
            )
        )
        assert not has_marker(3)

        opt_in_utc_timestamp_metadata(connection)
        connection.execute(
            text(
                """
                INSERT INTO public.timestamp_metadata_test_records
                    (id, created_at, payload)
                VALUES (4, :created_at, 'UTC delete')
                """
            ),
            {"created_at": datetime(2026, 4, 5, 6, 7, 8)},
        )
        assert has_marker(4)
        connection.execute(
            text(
                "DELETE FROM public.timestamp_metadata_test_records WHERE id = 4"
            )
        )
        assert not has_marker(4)

        opt_in_utc_timestamp_metadata(connection)
        connection.execute(
            text(
                """
                INSERT INTO public.timestamp_metadata_test_records
                    (id, created_at, payload)
                VALUES (5, NULL, 'UTC NULL insert')
                """
            )
        )
        assert not has_marker(5)

        row = connection.execute(
            text(
                """
                SELECT created_at
                FROM public.timestamp_metadata_test_records
                WHERE id = 1
                """
            )
        ).scalar_one()
        assert row == historical_time
    finally:
        transaction.rollback()
        connection.close()
        engine.dispose()
