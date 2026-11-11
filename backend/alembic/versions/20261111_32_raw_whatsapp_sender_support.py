"""Allow raw WhatsApp sender values without canonical lead identities."""

from alembic import op


revision = "20261111_32"
down_revision = "20261107_31"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE public.whatsapp_processed_messages
            DROP CONSTRAINT ck_whatsapp_processed_message_sender,
            ALTER COLUMN sender_e164 TYPE TEXT;

        ALTER TABLE public.whatsapp_consent_events
            DROP CONSTRAINT ck_whatsapp_consent_event_phone,
            ALTER COLUMN phone_e164 TYPE TEXT;

        ALTER TABLE public.whatsapp_consent_global_opt_outs
            DROP CONSTRAINT ck_whatsapp_consent_global_opt_out_phone,
            ALTER COLUMN phone_e164 TYPE TEXT;

        ALTER TABLE public.whatsapp_manual_send_attempts
            ALTER COLUMN phone_e164 DROP NOT NULL,
            ADD COLUMN recipient_phone TEXT
        """
    )
    op.execute(
        """
        GRANT CREATE ON SCHEMA public TO consent_owner;
        SET ROLE consent_owner;

        CREATE OR REPLACE FUNCTION public.enforce_lead_canonical_phone()
        RETURNS trigger
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog
        AS $function$
        BEGIN
            IF NEW.phone IS NOT DISTINCT FROM NEW.canonical_phone
            THEN
                RETURN NEW;
            END IF;

            IF TG_OP = 'INSERT'
               AND NEW.canonical_phone IS NULL
               AND NEW.source = 'WhatsApp'
            THEN
                RETURN NEW;
            END IF;

            IF TG_OP = 'UPDATE' THEN
                     IF OLD.canonical_phone IS NULL
                   AND NEW.canonical_phone IS NULL
                         AND NEW.source = 'WhatsApp'
                   AND NEW.phone IS NOT DISTINCT FROM OLD.phone
                THEN
                    RETURN NEW;
                END IF;
                IF OLD.canonical_phone IS NULL
                   AND NEW.canonical_phone IS NOT NULL
                   AND NEW.phone IS NOT DISTINCT FROM OLD.phone
                   AND EXISTS (
                        SELECT 1
                        FROM public.lead_phone_identity_reviews AS review
                        WHERE review.lead_id = NEW.lead_id
                          AND review.phone_snapshot IS NOT DISTINCT FROM
                              NEW.phone
                          AND review.canonical_phone = NEW.canonical_phone
                          AND review.application_xid = pg_current_xact_id()
                   )
                THEN
                    RETURN NEW;
                END IF;
            END IF;

            RAISE EXCEPTION
                'Lead phone must equal its canonical identity unless an '
                'authorized legacy identity review exists';
        END;
        $function$;

        DO $migration$
        DECLARE
            function_definition TEXT;
            old_phone_check TEXT :=
                'OR regexp_replace(lead_phone, ''[^0-9]'', '''', ''g'') <>';
            new_phone_check TEXT :=
                'OR lead_phone <> NEW.phone_e164 AND '
                || 'regexp_replace(lead_phone, ''[^0-9]'', '''', ''g'') <>';
        BEGIN
            function_definition := pg_get_functiondef(
                'public.trg_whatsapp_consent_event_validate()'::REGPROCEDURE
            );
            IF position(old_phone_check IN function_definition) = 0 THEN
                RAISE EXCEPTION
                    'Unexpected WhatsApp consent-event phone validation';
            END IF;
            EXECUTE replace(
                function_definition,
                old_phone_check,
                new_phone_check
            );
        END;
        $migration$;

        CREATE OR REPLACE FUNCTION public.record_verified_whatsapp_inbound(
            p_provider_message_id TEXT,
            p_sender_e164 TEXT,
            p_message_type TEXT,
            p_message_text TEXT,
            p_received_at TIMESTAMPTZ
        )
        RETURNS BOOLEAN
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, consent_crypto
        AS $function$
        DECLARE
            content_hash TEXT;
            is_opt_out BOOLEAN;
        BEGIN
            IF p_provider_message_id IS NULL
               OR char_length(p_provider_message_id) > 512
               OR p_provider_message_id !~ '^[A-Za-z0-9._:-]+$'
               OR p_sender_e164 IS NULL
               OR p_sender_e164 = ''
               OR p_message_type IS NULL
               OR p_message_type = ''
            THEN
                RAISE EXCEPTION 'Invalid verified inbound message metadata';
            END IF;

            IF p_message_text IS NOT NULL THEN
                content_hash := encode(
                    consent_crypto.digest(
                        convert_to(p_message_text, 'UTF8'),
                        'sha256'
                    ),
                    'hex'
                );
            END IF;

            is_opt_out := public.is_whatsapp_opt_out_message(
                p_message_type,
                p_message_text
            );

            INSERT INTO public.whatsapp_processed_messages (
                message_id,
                received_at,
                direction,
                sender_e164,
                provider_message_id,
                message_type,
                message_content_sha256,
                opt_out_detected,
                signature_verified
            )
            VALUES (
                p_provider_message_id,
                p_received_at,
                'inbound',
                p_sender_e164,
                p_provider_message_id,
                p_message_type,
                content_hash,
                is_opt_out,
                true
            )
            ON CONFLICT (message_id) DO NOTHING;

            RETURN FOUND;
        END;
        $function$;

        CREATE OR REPLACE FUNCTION public.link_verified_whatsapp_message(
            p_message_id TEXT,
            p_lead_id INTEGER
        )
        RETURNS BOOLEAN
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog
        AS $function$
        DECLARE
            message_row public.whatsapp_processed_messages%ROWTYPE;
            lead_phone TEXT;
        BEGIN
            SELECT message.*
            INTO message_row
            FROM public.whatsapp_processed_messages AS message
            WHERE message.message_id = p_message_id
            FOR UPDATE;

            IF NOT FOUND THEN
                RETURN false;
            END IF;

            IF message_row.signature_verified THEN
                SELECT lead.phone
                INTO lead_phone
                FROM public.leads AS lead
                WHERE lead.lead_id = p_lead_id;

                IF NOT FOUND
                   OR lead_phone IS NULL
                   OR (
                        lead_phone IS DISTINCT FROM message_row.sender_e164
                        AND regexp_replace(
                            lead_phone, '[^0-9]', '', 'g'
                        ) IS DISTINCT FROM message_row.sender_e164
                   )
                THEN
                    RAISE EXCEPTION
                        'Verified inbound sender does not match lead';
                END IF;
            END IF;

            UPDATE public.whatsapp_processed_messages
            SET lead_id = p_lead_id
            WHERE message_id = p_message_id;
            RETURN true;
        END;
        $function$;

        RESET ROLE;
        REVOKE CREATE ON SCHEMA public FROM consent_owner;
        REVOKE ALL ON FUNCTION
            public.enforce_lead_canonical_phone(),
            public.record_verified_whatsapp_inbound(
                TEXT, TEXT, TEXT, TEXT, TIMESTAMPTZ
            )
            FROM PUBLIC, consent_runtime;
        GRANT EXECUTE ON FUNCTION
            public.record_verified_whatsapp_inbound(
                TEXT, TEXT, TEXT, TEXT, TIMESTAMPTZ
            )
            TO consent_runtime
        """
    )


def downgrade() -> None:
    raise RuntimeError(
        "Raw WhatsApp sender support is forward-only"
    )
