import os
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

import backend.leads as leads
import backend.main as main
import backend.staff as staff


TEST_DSN = os.getenv("ASSIGNED_TO_TEST_DSN")
REVISION = "20261126_42"
PARENT_REVISION = "20261119_41"


@pytest.mark.skipif(
    not TEST_DSN,
    reason="set ASSIGNED_TO_TEST_DSN to an isolated local PostgreSQL clone",
)
def test_assigned_to_backfill_and_apis_preserve_assignment_history_postgres(
    monkeypatch,
):
    test_url = make_url(TEST_DSN)
    assert test_url.host in {"127.0.0.1", "localhost", "::1"}
    assert test_url.database.startswith(
        "meta_lead_test_db_assigned_to_test_"
    )
    test_engine = create_engine(TEST_DSN, pool_pre_ping=True)
    project_root = Path(__file__).resolve().parent
    config = Config(str(project_root / "backend" / "alembic.ini"))
    config.set_main_option(
        "script_location",
        str(project_root / "backend" / "alembic"),
    )
    marker = f"AssignedToTest{uuid4().hex}"
    lead_ids = []
    user_ids = []

    try:
        with test_engine.begin() as connection:
            assert connection.execute(
                text("SELECT version_num FROM public.alembic_version")
            ).scalar_one() == PARENT_REVISION
            assert connection.execute(
                text(
                    """
                    SELECT count(*)
                    FROM information_schema.columns
                    WHERE table_schema = 'public'
                      AND table_name = 'leads'
                      AND column_name = 'assigned_to_salesperson_id'
                    """
                )
            ).scalar_one() == 0
            assignment_type_id = connection.execute(
                text(
                    """
                    SELECT assigned_type_id
                    FROM public.lead_assignments
                    ORDER BY id
                    LIMIT 1
                    """
                )
            ).scalar_one()

            for suffix, status in (
                ("alpha", 1),
                ("beta", 1),
                ("inactive", 0),
            ):
                user_id = connection.execute(
                    text(
                        """
                        INSERT INTO public.users
                            (first_name, last_name, email, password,
                             user_type_id, status)
                        VALUES
                            (:first_name, :last_name, :email, 'synthetic-only',
                             3, :status)
                        RETURNING user_id
                        """
                    ),
                    {
                        "first_name": f"{marker} {suffix.title()}",
                        "last_name": "Salesperson",
                        "email": f"{marker.lower()}-{suffix}@example.invalid",
                        "status": status,
                    },
                ).scalar_one()
                user_ids.append(user_id)

            for index in range(4):
                lead_id = connection.execute(
                    text(
                        """
                        INSERT INTO public.leads
                            (name, created_at, updated_at)
                        VALUES
                            (:name, :created_at, :created_at)
                        RETURNING lead_id
                        """
                    ),
                    {
                        "name": f"{marker} Lead {index + 1}",
                        "created_at": datetime(2026, 1, 1, 12) + timedelta(
                            days=index
                        ),
                    },
                ).scalar_one()
                lead_ids.append(lead_id)

            def insert_assignment(
                lead_id,
                user_id,
                assigned_day,
                unassigned_day=None,
            ):
                connection.execute(
                    text(
                        """
                        INSERT INTO public.lead_assignments
                            (lead_id, user_id, assigned_type_id,
                             assigned_at, unassigned_at, comments)
                        VALUES
                            (:lead_id, :user_id, :assigned_type_id,
                             :assigned_at, :unassigned_at, :comments)
                        """
                    ),
                    {
                        "lead_id": lead_id,
                        "user_id": user_id,
                        "assigned_type_id": assignment_type_id,
                        "assigned_at": datetime(2026, 1, 1, 12)
                        + timedelta(days=assigned_day),
                        "unassigned_at": (
                            datetime(2026, 1, 1, 12)
                            + timedelta(days=unassigned_day)
                            if unassigned_day is not None
                            else None
                        ),
                        "comments": f"{marker} history",
                    },
                )

            alpha_id, beta_id, inactive_id = user_ids
            first_lead, second_lead, unassigned_lead, duplicate_lead = lead_ids
            insert_assignment(first_lead, alpha_id, 0, 1)
            insert_assignment(first_lead, beta_id, 2)
            insert_assignment(second_lead, alpha_id, 0)
            insert_assignment(unassigned_lead, beta_id, 0, 1)
            insert_assignment(duplicate_lead, alpha_id, 0)
            insert_assignment(duplicate_lead, inactive_id, 1)

        def assignment_history():
            with test_engine.connect() as connection:
                return connection.execute(
                    text(
                        """
                        SELECT id, lead_id, user_id, assigned_type_id,
                               assigned_at, unassigned_at, comments
                        FROM public.lead_assignments
                        WHERE lead_id = ANY(:lead_ids)
                        ORDER BY id
                        """
                    ),
                    {"lead_ids": lead_ids},
                ).all()

        history_before = assignment_history()
        monkeypatch.setenv("DATABASE_URL", TEST_DSN)
        command.upgrade(config, REVISION)

        with test_engine.connect() as connection:
            column = connection.execute(
                text(
                    """
                    SELECT data_type, is_nullable
                    FROM information_schema.columns
                    WHERE table_schema = 'public'
                      AND table_name = 'leads'
                      AND column_name = 'assigned_to_salesperson_id'
                    """
                )
            ).one()
            assert column == ("integer", "YES")
            foreign_key = connection.execute(
                text(
                    """
                    SELECT pg_get_constraintdef(oid)
                    FROM pg_constraint
                    WHERE conname = 'fk_leads_assigned_to_salesperson'
                    """
                )
            ).scalar_one()
            assert "FOREIGN KEY (assigned_to_salesperson_id)" in foreign_key
            assert "REFERENCES users(user_id)" in foreign_key
            assert "ON DELETE RESTRICT" in foreign_key
            assert connection.execute(
                text(
                    """
                    SELECT indexdef
                    FROM pg_indexes
                    WHERE schemaname = 'public'
                      AND indexname = 'ix_leads_assigned_to_salesperson_id'
                    """
                )
            ).scalar_one()
            assignment_values = connection.execute(
                text(
                    """
                    SELECT lead_id, assigned_to_salesperson_id
                    FROM public.leads
                    WHERE lead_id = ANY(:lead_ids)
                    """
                ),
                {"lead_ids": lead_ids},
            ).all()
            assert dict(assignment_values) == {
                first_lead: beta_id,
                second_lead: alpha_id,
                unassigned_lead: None,
                duplicate_lead: inactive_id,
            }
            assert connection.execute(
                text("SELECT version_num FROM public.alembic_version")
            ).scalar_one() == REVISION
        assert assignment_history() == history_before

        monkeypatch.setattr(leads, "engine", test_engine)
        monkeypatch.setattr(staff, "engine", test_engine)
        monkeypatch.setitem(
            main.app.dependency_overrides,
            leads.admin_user,
            lambda: {"user_id": 1, "user_type_id": 1, "status": 1},
        )
        client = TestClient(main.app)
        admin_response = client.get(
            "/admin/leads",
            params={"search": marker},
        )
        assert admin_response.status_code == 200
        admin_rows = {
            row["lead_id"]: row for row in admin_response.json()["leads"]
        }
        assert admin_rows[first_lead]["assigned_to_salesperson_id"] == beta_id
        assert admin_rows[first_lead]["assigned_to_name"] == (
            f"{marker} Beta Salesperson"
        )
        assert admin_rows[first_lead]["assigned_to_is_active"] is True
        assert admin_rows[second_lead]["assigned_to_salesperson_id"] == alpha_id
        assert admin_rows[second_lead]["assigned_to_name"] == (
            f"{marker} Alpha Salesperson"
        )
        assert admin_rows[unassigned_lead]["assigned_to_salesperson_id"] is None
        assert admin_rows[unassigned_lead]["assigned_to_name"] is None
        assert admin_rows[unassigned_lead]["assigned_to_is_active"] is None
        assert admin_rows[duplicate_lead]["assigned_to_salesperson_id"] == (
            inactive_id
        )
        assert admin_rows[duplicate_lead]["assigned_to_name"] == (
            f"{marker} Inactive Salesperson"
        )
        assert admin_rows[duplicate_lead]["assigned_to_is_active"] is False

        monkeypatch.setitem(
            main.app.dependency_overrides,
            staff.sales_person_user,
            lambda: {
                "user_id": alpha_id,
                "user_type_id": 3,
                "status": 1,
            },
        )
        alpha_response = client.get(
            "/staff/sales-person/leads",
            params={"search": marker},
        )
        assert alpha_response.status_code == 200
        assert [
            row["lead_id"] for row in alpha_response.json()["leads"]
        ] == [second_lead]

        monkeypatch.setitem(
            main.app.dependency_overrides,
            staff.sales_person_user,
            lambda: {
                "user_id": beta_id,
                "user_type_id": 3,
                "status": 1,
            },
        )
        beta_response = client.get(
            "/staff/sales-person/leads",
            params={"search": marker},
        )
        assert beta_response.status_code == 200
        assert [
            row["lead_id"] for row in beta_response.json()["leads"]
        ] == [first_lead]

        command.downgrade(config, PARENT_REVISION)
        with test_engine.connect() as connection:
            assert connection.execute(
                text("SELECT version_num FROM public.alembic_version")
            ).scalar_one() == PARENT_REVISION
            assert connection.execute(
                text(
                    """
                    SELECT count(*)
                    FROM information_schema.columns
                    WHERE table_schema = 'public'
                      AND table_name = 'leads'
                      AND column_name = 'assigned_to_salesperson_id'
                    """
                )
            ).scalar_one() == 0
            assert connection.execute(
                text(
                    """
                    SELECT count(*)
                    FROM pg_constraint
                    WHERE conname = 'fk_leads_assigned_to_salesperson'
                    """
                )
            ).scalar_one() == 0
            assert connection.execute(
                text(
                    """
                    SELECT count(*)
                    FROM pg_indexes
                    WHERE schemaname = 'public'
                      AND indexname = 'ix_leads_assigned_to_salesperson_id'
                    """
                )
            ).scalar_one() == 0
        assert assignment_history() == history_before
    finally:
        current_revision = None
        try:
            with test_engine.connect() as connection:
                current_revision = connection.execute(
                    text(
                        "SELECT version_num FROM public.alembic_version"
                    )
                ).scalar_one()
        except Exception:
            test_engine.dispose()
            raise
        if current_revision == REVISION:
            command.downgrade(config, PARENT_REVISION)
        with test_engine.begin() as connection:
            if lead_ids:
                connection.execute(
                    text(
                        "DELETE FROM public.lead_assignments "
                        "WHERE lead_id = ANY(:lead_ids)"
                    ),
                    {"lead_ids": lead_ids},
                )
                connection.execute(
                    text(
                        "DELETE FROM public.leads "
                        "WHERE lead_id = ANY(:lead_ids)"
                    ),
                    {"lead_ids": lead_ids},
                )
            if user_ids:
                connection.execute(
                    text(
                        "DELETE FROM public.users "
                        "WHERE user_id = ANY(:user_ids)"
                    ),
                    {"user_ids": user_ids},
                )
        main.app.dependency_overrides.pop(leads.admin_user, None)
        main.app.dependency_overrides.pop(staff.sales_person_user, None)
        test_engine.dispose()
