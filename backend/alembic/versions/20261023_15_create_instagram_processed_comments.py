from alembic import op


revision = "20261023_15"
down_revision = "20261015_14"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS public.instagram_processed_comments (
            comment_id VARCHAR(255) PRIMARY KEY,
            status VARCHAR(50) NOT NULL DEFAULT 'processing',
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT ck_instagram_processed_comments_status
                CHECK (status IN (
                    'processing', 'replied', 'failed', 'skipped', 'unknown'
                ))
        )
        """
    )


def downgrade() -> None:
    op.drop_table("instagram_processed_comments", schema="public")
