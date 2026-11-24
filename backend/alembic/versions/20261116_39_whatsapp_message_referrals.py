"""Store WhatsApp message referral metadata."""

from alembic import op


revision = "20261116_39"
down_revision = "20261116_38"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE public.lead_messages
            ADD COLUMN whatsapp_referral JSONB,
            ADD CONSTRAINT ck_lead_messages_whatsapp_referral_object
                CHECK (
                    whatsapp_referral IS NULL
                    OR jsonb_typeof(whatsapp_referral) = 'object'
                )
        """
    )


def downgrade() -> None:
    raise RuntimeError(
        "WhatsApp message referral attribution is forward-only"
    )
