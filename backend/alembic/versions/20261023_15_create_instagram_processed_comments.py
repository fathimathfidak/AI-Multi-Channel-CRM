from alembic import op
import sqlalchemy as sa


revision = "20261023_15"
down_revision = "20261015_14"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "instagram_processed_comments",
        sa.Column("comment_id", sa.String(length=255), primary_key=True),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        schema="public",
    )


def downgrade() -> None:
    op.drop_table("instagram_processed_comments", schema="public")
