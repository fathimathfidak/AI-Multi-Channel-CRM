"""Persist approved-template metadata for follow-up attempts."""

from alembic import op


revision = "20261107_30"
down_revision = "20261106_29"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE public.whatsapp_customer_followup_stages
            ADD COLUMN template_name VARCHAR(256),
            ADD COLUMN template_language VARCHAR(16),
            ADD COLUMN template_approval_reference VARCHAR(512),
            ADD CONSTRAINT ck_whatsapp_followup_template_audit
                CHECK (
                    (
                        template_name IS NULL
                        AND template_language IS NULL
                        AND template_approval_reference IS NULL
                    )
                    OR (
                        template_name ~ '^[a-z][a-z0-9_]{0,255}$'
                        AND template_language ~
                            '^[a-z]{2,3}(_[A-Z]{2})?$'
                        AND template_approval_reference ~
                            '^[A-Za-z0-9][A-Za-z0-9._:/-]{0,511}$'
                        AND template_approval_reference NOT LIKE '%..%'
                        AND template_approval_reference NOT LIKE '%://%'
                    )
                )
        """
    )


def downgrade() -> None:
    raise RuntimeError(
        "WhatsApp follow-up template audit evidence is forward-only"
    )
