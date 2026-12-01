"""Index pending manual CRM follow-ups for reminder scheduling."""

from alembic import op


revision = "20261128_43"
down_revision = "20261126_42"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE INDEX ix_follow_ups_manual_reminder_schedule
        ON public.follow_ups (
            (COALESCE(f_next_datetime, f_datetime))
        )
        WHERE f_notes LIKE '%"_manual_crm_followup": true%'
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX public.ix_follow_ups_manual_reminder_schedule
        """
    )
