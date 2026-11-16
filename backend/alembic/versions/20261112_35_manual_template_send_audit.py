"""Persist approved-template metadata for manual WhatsApp send attempts."""

from alembic import op


revision = "20261112_35"
down_revision = "20261111_34"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE public.whatsapp_manual_send_attempts
            ADD COLUMN message_type TEXT NOT NULL DEFAULT 'text',
            ADD COLUMN template_name VARCHAR(256),
            ADD COLUMN template_language VARCHAR(16),
            ADD COLUMN template_components JSONB,
            ADD CONSTRAINT ck_whatsapp_manual_attempt_template_audit
                CHECK (
                    (
                        message_type = 'text'
                        AND template_name IS NULL
                        AND template_language IS NULL
                        AND template_components IS NULL
                    )
                    OR (
                        message_type = 'template'
                        AND template_name IS NOT NULL
                        AND template_name ~ '^[a-z][a-z0-9_]{0,255}$'
                        AND template_language IS NOT NULL
                        AND template_language ~
                            '^[a-z]{2,3}(_[A-Z]{2})?$'
                        AND template_components IS NOT NULL
                        AND jsonb_typeof(template_components) = 'array'
                    )
                )
        """
    )


def downgrade() -> None:
    raise RuntimeError(
        "Manual WhatsApp template send evidence is forward-only"
    )
