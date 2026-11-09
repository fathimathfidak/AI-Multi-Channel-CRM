"""Add persistent WhatsApp message and first-reply claims."""

from alembic import op


revision = "20261026_16"
down_revision = "20261026_15"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE public.whatsapp_processed_messages (
            message_id TEXT PRIMARY KEY,
            lead_id INTEGER NULL REFERENCES public.leads(lead_id)
                ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    op.execute(
        """
        CREATE TABLE public.whatsapp_common_auto_replies (
            lead_id INTEGER PRIMARY KEY REFERENCES public.leads(lead_id)
                ON DELETE CASCADE,
            inbound_message_id TEXT NOT NULL UNIQUE
                REFERENCES public.whatsapp_processed_messages(message_id)
                ON DELETE CASCADE,
            status TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT ck_whatsapp_common_auto_replies_status
                CHECK (status IN ('processing', 'replied', 'failed', 'unknown'))
        )
        """
    )


def downgrade() -> None:
    raise RuntimeError(
        "WhatsApp message idempotency migration is forward-only"
    )
