"""Persist manual WhatsApp send attempts for safe reconciliation."""

from alembic import op


revision = "20261106_28"
down_revision = "20261102_27"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE public.whatsapp_manual_send_attempts (
            attempt_id UUID PRIMARY KEY,
            lead_id INTEGER NOT NULL
                REFERENCES public.leads(lead_id) ON DELETE RESTRICT,
            sales_person_id INTEGER NOT NULL
                REFERENCES public.users(user_id) ON DELETE RESTRICT,
            phone_e164 VARCHAR(16) NOT NULL,
            message_text TEXT NOT NULL,
            status TEXT NOT NULL
                CHECK (status IN (
                    'processing', 'accepted', 'failed', 'unknown'
                )),
            provider_message_id TEXT UNIQUE,
            started_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            accepted_at TIMESTAMPTZ,
            completed_at TIMESTAMPTZ,
            history_recorded_at TIMESTAMPTZ,
            outcome_reason TEXT,
            reconciliation_reference TEXT,
            reconciled_by INTEGER
                REFERENCES public.users(user_id) ON DELETE RESTRICT,
            reconciled_at TIMESTAMPTZ,
            CONSTRAINT ck_whatsapp_manual_attempt_phone
                CHECK (phone_e164 ~ '^\\+[1-9][0-9]{1,14}$'),
            CONSTRAINT ck_whatsapp_manual_attempt_provider_id
                CHECK (
                    provider_message_id IS NULL
                    OR (
                        char_length(provider_message_id) BETWEEN 1 AND 512
                        AND provider_message_id ~ '^[A-Za-z0-9._:-]+$'
                    )
                ),
            CONSTRAINT ck_whatsapp_manual_attempt_acceptance
                CHECK (
                    (provider_message_id IS NULL) = (accepted_at IS NULL)
                    AND (
                        status <> 'accepted'
                        OR (
                            provider_message_id IS NOT NULL
                            AND completed_at IS NOT NULL
                            AND history_recorded_at IS NOT NULL
                        )
                    )
                ),
            CONSTRAINT ck_whatsapp_manual_attempt_reconciliation
                CHECK (
                    (
                        reconciliation_reference IS NULL
                        AND reconciled_by IS NULL
                        AND reconciled_at IS NULL
                    )
                    OR (
                        status IN ('accepted', 'failed')
                        AND reconciliation_reference ~
                            '^[A-Za-z0-9][A-Za-z0-9._:/-]{0,511}$'
                        AND reconciliation_reference NOT LIKE '%..%'
                        AND reconciliation_reference NOT LIKE '%://%'
                        AND reconciled_by IS NOT NULL
                        AND reconciled_at IS NOT NULL
                    )
                )
        );

        CREATE INDEX ix_whatsapp_manual_send_attempts_unresolved
            ON public.whatsapp_manual_send_attempts
                (started_at, attempt_id)
            WHERE status IN ('processing', 'unknown')
        """
    )


def downgrade() -> None:
    raise RuntimeError(
        "Manual WhatsApp send attempt evidence is forward-only"
    )
