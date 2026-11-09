"""Track initial WhatsApp send attempts for safe reconciliation."""

from alembic import op


revision = "20261030_21"
down_revision = "20261029_20"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE public.whatsapp_common_auto_replies
            ADD COLUMN sales_person_id INTEGER
                REFERENCES public.users(user_id) ON DELETE SET NULL,
            ADD COLUMN send_tracking_enabled BOOLEAN NOT NULL DEFAULT false,
            ADD COLUMN send_started_at TIMESTAMPTZ,
            ADD CONSTRAINT ck_whatsapp_common_auto_reply_send_tracking
                CHECK (send_started_at IS NULL OR send_tracking_enabled)
        """
    )


def downgrade() -> None:
    raise RuntimeError(
        "WhatsApp reply attempt evidence is forward-only"
    )
