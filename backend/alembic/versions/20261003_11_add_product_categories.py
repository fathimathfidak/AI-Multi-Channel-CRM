"""Add generic product categories and nullable Product relationship."""

from alembic import op
import sqlalchemy as sa


revision = "20261003_11"
down_revision = "20260918_10"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "product_categories",
        sa.Column("category_id", sa.Integer(), primary_key=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("image_path", sa.Text(), nullable=True),
        sa.Column("status", sa.SmallInteger(),
                  nullable=False, server_default="1"),
    )
    op.execute(
        "INSERT INTO public.product_categories (title, description, status) "
        "VALUES ('Vehicle', 'Vehicles and automobiles', 1)"
    )
    op.add_column(
        "products", sa.Column("category_id", sa.Integer(), nullable=True)
    )
    op.create_foreign_key(
        "fk_products_category",
        "products",
        "product_categories",
        ["category_id"],
        ["category_id"],
        ondelete="RESTRICT",
        onupdate="NO ACTION",
    )
    op.create_index(
        "ix_products_category_id", "products", ["category_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_products_category_id", table_name="products")
    op.drop_constraint(
        "fk_products_category", "products", type_="foreignkey"
    )
    op.drop_column("products", "category_id")
    op.drop_table("product_categories")
