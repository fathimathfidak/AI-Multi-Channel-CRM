"""Reconcile Instagram comment processing idempotently."""

from alembic import op


revision = "20261026_15"
down_revision = "20261015_14"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS public.instagram_processed_comments (
            comment_id TEXT PRIMARY KEY,
            status TEXT NOT NULL DEFAULT 'processing',
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT ck_instagram_processed_comments_status
                CHECK (status IN (
                    'processing', 'replied', 'failed', 'skipped', 'unknown'
                ))
        )
        """
    )
    op.execute(
        """
        ALTER TABLE public.instagram_processed_comments
        ADD COLUMN IF NOT EXISTS updated_at
            TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM public.instagram_processed_comments
                WHERE status NOT IN (
                    'processing', 'replied', 'failed', 'skipped',
                    'unknown', 'sent'
                )
            ) THEN
                RAISE EXCEPTION
                    'instagram_processed_comments contains unsupported status values';
            END IF;
        END;
        $$
        """
    )
    # The former webhook wrote sent only after Meta's response passed
    # _json_response, so these legacy rows represent confirmed replies.
    op.execute(
        """
        UPDATE public.instagram_processed_comments
        SET status = 'replied', updated_at = CURRENT_TIMESTAMP
        WHERE status = 'sent'
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_constraint
                WHERE conname = 'ck_instagram_processed_comments_status'
                  AND conrelid =
                      'public.instagram_processed_comments'::regclass
            ) THEN
                ALTER TABLE public.instagram_processed_comments
                ADD CONSTRAINT ck_instagram_processed_comments_status
                CHECK (status IN (
                    'processing', 'replied', 'failed', 'skipped', 'unknown'
                ));
            END IF;
        END;
        $$
        """
    )


def downgrade() -> None:
    raise RuntimeError(
        "Instagram comment status reconciliation is forward-only"
    )
