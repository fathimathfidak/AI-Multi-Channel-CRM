"""Separate provider event time from WhatsApp webhook ingestion time."""

from alembic import op


revision = "20261101_25"
down_revision = "20261101_24"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE public.whatsapp_processed_messages
            ADD COLUMN provider_event_at TIMESTAMPTZ,
            ADD COLUMN ingested_at TIMESTAMPTZ
        """
    )
    op.execute(
        """
        UPDATE public.whatsapp_processed_messages
        SET ingested_at = created_at
        WHERE ingested_at IS NULL
        """
    )
    op.execute(
        """
        ALTER TABLE public.whatsapp_processed_messages
            ALTER COLUMN ingested_at SET DEFAULT clock_timestamp(),
            ALTER COLUMN ingested_at SET NOT NULL
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.record_verified_whatsapp_inbound(
            p_provider_message_id TEXT,
            p_sender_e164 TEXT,
            p_message_type TEXT,
            p_message_text TEXT,
            p_received_at TIMESTAMPTZ,
            p_provider_event_at TIMESTAMPTZ
        )
        RETURNS BOOLEAN
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog
        AS $$
        DECLARE
            inserted_message BOOLEAN;
        BEGIN
            inserted_message :=
                public.record_verified_whatsapp_inbound(
                    p_provider_message_id,
                    p_sender_e164,
                    p_message_type,
                    p_message_text,
                    p_received_at
                );

            IF inserted_message THEN
                UPDATE public.whatsapp_processed_messages
                SET provider_event_at = p_provider_event_at
                WHERE message_id = p_provider_message_id;
            END IF;

            RETURN inserted_message;
        END;
        $$
        """
    )
    op.execute(
        """
        REVOKE ALL ON FUNCTION
            public.record_verified_whatsapp_inbound(
                TEXT, TEXT, TEXT, TEXT, TIMESTAMPTZ
            )
            FROM PUBLIC;
        REVOKE ALL ON FUNCTION
            public.record_verified_whatsapp_inbound(
                TEXT, TEXT, TEXT, TEXT, TIMESTAMPTZ, TIMESTAMPTZ
            )
            FROM PUBLIC, consent_runtime;
        ALTER FUNCTION public.record_verified_whatsapp_inbound(
            TEXT, TEXT, TEXT, TEXT, TIMESTAMPTZ, TIMESTAMPTZ
        ) OWNER TO consent_owner;
        GRANT EXECUTE ON FUNCTION
            public.record_verified_whatsapp_inbound(
                TEXT, TEXT, TEXT, TEXT, TIMESTAMPTZ, TIMESTAMPTZ
            )
            TO consent_runtime
        """
    )


def downgrade() -> None:
    raise RuntimeError(
        "WhatsApp event timestamp migration is forward-only"
    )
