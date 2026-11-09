"""Use PostgreSQL-compatible template approval reference validation."""

from alembic import op


revision = "20261107_31"
down_revision = "20261107_30"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE public.whatsapp_customer_followup_stages
            DROP CONSTRAINT ck_whatsapp_followup_template_audit,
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
                        AND char_length(template_approval_reference)
                            BETWEEN 1 AND 512
                        AND template_approval_reference ~
                            '^[A-Za-z0-9][A-Za-z0-9._:/-]*$'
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
