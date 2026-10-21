"""Link task notifications to their task."""

from alembic import op
import sqlalchemy as sa


revision = "20260916_09"
down_revision = "20260916_08"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("notification_table", sa.Column(
        "task_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_notification_task", "notification_table", "tasks",
        ["task_id"], ["task_id"],
    )


def downgrade() -> None:
    op.drop_constraint("fk_notification_task",
                       "notification_table", type_="foreignkey")
    op.drop_column("notification_table", "task_id")
