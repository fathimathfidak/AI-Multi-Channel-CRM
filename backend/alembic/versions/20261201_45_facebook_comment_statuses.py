"""Normalize Facebook comment outcomes and constrain supported states."""

from alembic import op


revision = "20261201_45_fb_comment_status"
down_revision = "20261130_44"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE public.facebook_processed_comments
        SET status = 'replied', updated_at = CURRENT_TIMESTAMP
        WHERE status = 'sent'
        """
    )
    op.execute(
        """
        UPDATE public.facebook_processed_comments
        SET status = 'skipped', updated_at = CURRENT_TIMESTAMP
        WHERE status = 'self'
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM public.facebook_processed_comments
                WHERE status NOT IN (
                    'processing', 'replied', 'failed', 'skipped', 'unknown'
                )
            ) THEN
                RAISE EXCEPTION
                    'facebook_processed_comments contains unsupported status values';
            END IF;

            IF NOT EXISTS (
                SELECT 1
                FROM pg_constraint
                WHERE conname = 'ck_facebook_processed_comments_status'
                  AND conrelid =
                      'public.facebook_processed_comments'::regclass
            ) THEN
                ALTER TABLE public.facebook_processed_comments
                ADD CONSTRAINT ck_facebook_processed_comments_status
                CHECK (status IN (
                    'processing', 'replied', 'failed', 'skipped', 'unknown'
                ));
            END IF;
        END;
        $$;
        """
    )


def downgrade() -> None:
    raise RuntimeError(
        "Facebook comment status reconciliation is forward-only"
    )
