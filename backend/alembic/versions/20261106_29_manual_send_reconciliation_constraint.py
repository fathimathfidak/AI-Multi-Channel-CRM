"""Use a PostgreSQL-compatible unbounded evidence reference pattern."""

from alembic import op


revision = "20261106_29"
down_revision = "20261106_28"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE public.whatsapp_manual_send_attempts
            DROP CONSTRAINT ck_whatsapp_manual_attempt_reconciliation,
            ADD CONSTRAINT ck_whatsapp_manual_attempt_reconciliation
                CHECK (
                    (
                        reconciliation_reference IS NULL
                        AND reconciled_by IS NULL
                        AND reconciled_at IS NULL
                    )
                    OR (
                        status IN ('accepted', 'failed')
                        AND char_length(reconciliation_reference)
                            BETWEEN 1 AND 512
                        AND reconciliation_reference ~
                            '^[A-Za-z0-9][A-Za-z0-9._:/-]*$'
                        AND reconciliation_reference NOT LIKE '%..%'
                        AND reconciliation_reference NOT LIKE '%://%'
                        AND reconciled_by IS NOT NULL
                        AND reconciled_at IS NOT NULL
                    )
                )
        """
    )


def downgrade() -> None:
    raise RuntimeError(
        "Manual WhatsApp reconciliation constraints are forward-only"
    )
