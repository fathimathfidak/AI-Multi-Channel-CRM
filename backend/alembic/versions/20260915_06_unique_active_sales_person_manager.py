"""Prevent a Sales Person from having multiple active managers."""

from alembic import op


revision = "20260915_06"
down_revision = "20260911_05"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS
        uq_business_manager_assignments_active_sales_person
        ON public.business_manager_assignments (sales_person_id)
        WHERE unassigned_at IS NULL
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS
        public.uq_business_manager_assignments_active_sales_person
        """
    )
