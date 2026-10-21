"""Add selling price to products."""

from alembic import op
import sqlalchemy as sa


revision = "20261015_14"
down_revision = "20261003_13"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "products",
        sa.Column("selling_price", sa.Numeric(12, 2), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("products", "selling_price")
