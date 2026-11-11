"""Allow Meta's padded WhatsApp provider message IDs."""

from alembic import op


revision = "20261111_34"
down_revision = "20261111_33"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE public.whatsapp_manual_send_attempts
            DROP CONSTRAINT ck_whatsapp_manual_attempt_provider_id,
            ADD CONSTRAINT ck_whatsapp_manual_attempt_provider_id
                CHECK (
                    provider_message_id IS NULL
                    OR (
                        char_length(provider_message_id) BETWEEN 1 AND 512
                        AND provider_message_id ~
                            '^[A-Za-z0-9._:-]+={0,2}$'
                    )
                )
        """
    )


def downgrade() -> None:
    raise RuntimeError(
        "Padded Meta provider message IDs are forward-only"
    )
