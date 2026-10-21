"""Add securely stored Instagram account connections and OAuth state."""

from alembic import op
import sqlalchemy as sa


revision = "20261003_13"
down_revision = "20261003_12"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "social_accounts",
        sa.Column("social_account_id", sa.Integer(), primary_key=True),
        sa.Column("platform", sa.String(30), nullable=False),
        sa.Column("external_account_id", sa.String(255), nullable=False),
        sa.Column("username", sa.String(255), nullable=False),
        sa.Column("account_type", sa.String(50), nullable=False),
        sa.Column("access_token_encrypted", sa.Text(), nullable=True),
        sa.Column("token_expires_at", sa.DateTime(
            timezone=True), nullable=True),
        sa.Column("granted_scopes", sa.Text(), nullable=False),
        sa.Column("status", sa.SmallInteger(),
                  nullable=False, server_default="1"),
        sa.Column("connected_by", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.CheckConstraint("status IN (1, 2)",
                           name="ck_social_accounts_status"),
        sa.ForeignKeyConstraint(
            ["connected_by"], ["users.user_id"],
            name="fk_social_accounts_connected_by", ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "platform", "external_account_id",
            name="uq_social_accounts_platform_external_id",
        ),
        schema="public",
    )
    op.create_index(
        "ix_social_accounts_connected_by", "social_accounts", ["connected_by"],
        schema="public",
    )
    op.create_table(
        "instagram_oauth_states",
        sa.Column("state_hash", sa.String(64), primary_key=True),
        sa.Column("admin_user_id", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.ForeignKeyConstraint(
            ["admin_user_id"], ["users.user_id"],
            name="fk_instagram_oauth_states_admin", ondelete="CASCADE",
        ),
        schema="public",
    )
    op.create_index(
        "ix_instagram_oauth_states_expires_at",
        "instagram_oauth_states", ["expires_at"], schema="public",
    )
    op.add_column(
        "social_media_posts",
        sa.Column("social_account_id", sa.Integer(), nullable=True),
        schema="public",
    )
    op.create_foreign_key(
        "fk_social_media_posts_account",
        "social_media_posts",
        "social_accounts",
        ["social_account_id"], ["social_account_id"],
        ondelete="RESTRICT", onupdate="NO ACTION",
        source_schema="public", referent_schema="public",
    )
    op.create_index(
        "ix_social_media_posts_social_account_id",
        "social_media_posts", ["social_account_id"], schema="public",
    )


def downgrade() -> None:
    op.drop_index(
        "ix_social_media_posts_social_account_id",
        table_name="social_media_posts", schema="public",
    )
    op.drop_constraint(
        "fk_social_media_posts_account", "social_media_posts",
        type_="foreignkey", schema="public",
    )
    op.drop_column("social_media_posts", "social_account_id", schema="public")
    op.drop_index(
        "ix_instagram_oauth_states_expires_at",
        table_name="instagram_oauth_states", schema="public",
    )
    op.drop_table("instagram_oauth_states", schema="public")
    op.drop_index(
        "ix_social_accounts_connected_by",
        table_name="social_accounts", schema="public",
    )
    op.drop_table("social_accounts", schema="public")
