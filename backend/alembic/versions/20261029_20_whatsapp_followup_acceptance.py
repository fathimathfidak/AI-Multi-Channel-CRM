"""Persist confirmed initial WhatsApp reply acceptance."""

from alembic import op


revision = "20261029_20"
down_revision = "20261028_19"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE public.whatsapp_common_auto_replies
            ADD COLUMN provider_message_id TEXT,
            ADD COLUMN accepted_at TIMESTAMPTZ,
            ADD CONSTRAINT uq_whatsapp_common_auto_reply_provider_message
                UNIQUE (provider_message_id),
            ADD CONSTRAINT ck_whatsapp_common_auto_reply_acceptance_pair
                CHECK (
                    (provider_message_id IS NULL) = (accepted_at IS NULL)
                ),
            ADD CONSTRAINT ck_whatsapp_common_auto_reply_provider_message_id
                CHECK (
                    provider_message_id IS NULL
                    OR (
                        char_length(provider_message_id) BETWEEN 1 AND 512
                        AND provider_message_id ~ '^[A-Za-z0-9._:-]+$'
                    )
                )
        """
    )
    op.execute(
        """
        ALTER TABLE public.whatsapp_customer_followup_sequences
            ADD COLUMN trigger_received_at TIMESTAMPTZ
        """
    )
    op.execute(
        """
        CREATE INDEX ix_whatsapp_customer_followup_stage_stale_claim
            ON public.whatsapp_customer_followup_stages
                (attempted_at, stage_id)
            WHERE status = 'processing'
        """
    )


def downgrade() -> None:
    raise RuntimeError(
        "WhatsApp acceptance evidence is forward-only"
    )
