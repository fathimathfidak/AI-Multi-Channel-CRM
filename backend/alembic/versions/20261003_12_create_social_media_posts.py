"""Create CRM-side social media post records linked to Products."""

from alembic import op
import sqlalchemy as sa


revision = "20261003_12"
down_revision = "20261003_11"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "social_media_posts",
        sa.Column("social_post_id", sa.Integer(), primary_key=True),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("platform", sa.String(length=30), nullable=False),
        sa.Column("external_post_id", sa.String(length=255), nullable=False),
        sa.Column("post_title", sa.String(length=255), nullable=True),
        sa.Column("post_url", sa.Text(), nullable=True),
        sa.Column("status", sa.SmallInteger(),
                  nullable=False, server_default="1"),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.CheckConstraint(
            "platform IN ('Instagram', 'Facebook', 'YouTube')",
            name="ck_social_media_posts_platform",
        ),
        sa.CheckConstraint(
            "status IN (1, 2)", name="ck_social_media_posts_status"
        ),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["products.product_id"],
            name="fk_social_media_posts_product",
            ondelete="RESTRICT",
            onupdate="NO ACTION",
        ),
        sa.UniqueConstraint(
            "platform",
            "external_post_id",
            name="uq_social_media_posts_platform_external_id",
        ),
        schema="public",
    )
    op.create_index(
        "ix_social_media_posts_product_id",
        "social_media_posts",
        ["product_id"],
        schema="public",
    )


def downgrade() -> None:
    op.drop_index(
        "ix_social_media_posts_product_id",
        table_name="social_media_posts",
        schema="public",
    )
    op.drop_table("social_media_posts", schema="public")
