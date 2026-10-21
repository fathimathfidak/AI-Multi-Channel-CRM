"""Link follow-up reminder notifications to their Follow-Up."""

from alembic import op
import sqlalchemy as sa


revision = "20260918_10"
down_revision = "20260916_09"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("notification_table", sa.Column(
        "follow_up_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_notification_follow_up", "notification_table", "follow_ups",
        ["follow_up_id"], ["follow_id"],
    )
    op.execute(
        """
        CREATE UNIQUE INDEX uq_notification_follow_up_day
        ON public.notification_table (follow_up_id, (created_datetime::date))
        WHERE follow_up_id IS NOT NULL
        """
    )


def downgrade() -> None:
    op.drop_index("uq_notification_follow_up_day",
                  table_name="notification_table")
    op.drop_constraint(
        "fk_notification_follow_up", "notification_table",
        type_="foreignkey")
    op.drop_column("notification_table", "follow_up_id")
