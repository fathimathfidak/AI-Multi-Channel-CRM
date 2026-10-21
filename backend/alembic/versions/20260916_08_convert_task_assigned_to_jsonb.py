"""Store multiple task assignees as a JSONB user ID array."""

from alembic import op
from sqlalchemy.dialects import postgresql


revision = "20260916_08"
down_revision = "20260916_07"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("tasks_assigned_to_fkey", "tasks", type_="foreignkey")
    op.alter_column(
        "tasks",
        "assigned_to",
        existing_type=postgresql.INTEGER(),
        type_=postgresql.JSONB(),
        postgresql_using="jsonb_build_array(assigned_to)",
        nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "tasks",
        "assigned_to",
        existing_type=postgresql.JSONB(),
        type_=postgresql.INTEGER(),
        postgresql_using="(assigned_to->>0)::integer",
        nullable=False,
    )
    op.create_foreign_key(
        "tasks_assigned_to_fkey",
        "tasks",
        "users",
        ["assigned_to"],
        ["user_id"],
    )
