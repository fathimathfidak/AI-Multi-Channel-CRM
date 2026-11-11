"""Add securely stored Facebook OAuth states.

Revision ID: 20261026_17
Revises: 20261023_16
Create Date: 2026-10-26 13:50:00
"""

from alembic import op
import sqlalchemy as sa


revision = "20261026_17_fb"
down_revision = "20261023_16"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "facebook_oauth_states",
        sa.Column("state_hash", sa.String(64), primary_key=True),
        sa.Column("admin_user_id", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        schema="public",
    )


def downgrade() -> None:
    op.drop_table("facebook_oauth_states", schema="public")
