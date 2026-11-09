"""Use one deterministic classifier for WhatsApp opt-out messages."""

from alembic import op


revision = "20261031_22"
down_revision = "20261030_21"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION public.is_whatsapp_opt_out_message(
            p_message_type TEXT,
            p_message_text TEXT
        )
        RETURNS BOOLEAN
        LANGUAGE SQL
        IMMUTABLE
        PARALLEL SAFE
        SET search_path = pg_catalog
        AS $$
            WITH input AS (
                SELECT regexp_replace(
                    lower(btrim(p_message_text)),
                    '[[:space:]]+',
                    ' ',
                    'g'
                ) AS message
            )
            SELECT CASE
                WHEN p_message_type IS DISTINCT FROM 'text'
                     OR p_message_text IS NULL
                    THEN false
                ELSE
                    message ~
                        '^[[:space:][:punct:]]*(stop|unsubscribe|cancel|end|quit)[[:space:][:punct:]]*$'
                    OR message ~
                        '^(please[[:space:]]+)?stop[[:space:][:punct:]]*$'
                    OR (
                        message !~
                            E'\\\\m(don''t|dont|do not)(\\\\s+want\\\\s+to)?\\\\s+stop\\\\M'
                        AND (
                            message ~
                                E'^(please\\\\s+)?stop\\\\M.{0,60}\\\\m(messaging|contacting|texting|calling|reaching\\\\s+out)\\\\M'
                            OR message ~
                                E'^(please\\\\s+)?stop\\\\s+sending\\\\s+(me\\\\s+)?(these|all|any more|messages|texts|whatsapp messages)\\\\M'
                            OR message ~
                                E'^(please\\\\s+)?(do not|don''t|dont)\\\\s+(message|contact|text|call|send|reach\\\\s+out)\\\\s+(me|us)\\\\M'
                            OR message ~
                                E'^i (do not want|don''t want|dont want)\\\\s+((any more|more)\\\\s+)?(whatsapp\\\\s+)?(messages|texts|calls)\\\\M'
                            OR message ~
                                E'^(please\\\\s+)?(never|no longer)\\\\s+(contact|message|text|call)\\\\s+(me|us)\\\\M'
                            OR message ~
                                E'^(please\\\\s+)?unsubscribe(\\\\s+me)?\\\\M'
                            OR message ~
                                E'^(please\\\\s+)?opt\\\\s+out\\\\M'
                            OR message ~
                                E'^(i want to|i would like to|i''d like to)\\\\s+(unsubscribe|opt\\\\s+out)\\\\M'
                            OR message ~
                                E'^(please\\\\s+)?remove me from (your )?(contact|message|mailing) list\\\\M'
                            OR message ~
                                E'^(please\\\\s+)?take me off (your )?(contact|message|mailing) list\\\\M'
                            OR message ~
                                E'^i (want|need|would like) you to stop\\\\M.{0,60}\\\\m(messaging|contacting|texting|calling|reaching\\\\s+out)\\\\M'
                        )
                    )
            END
            FROM input
        $$;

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
        AS $$
        DECLARE
            content_hash TEXT;
            is_opt_out BOOLEAN;
        BEGIN
            IF p_provider_message_id IS NULL
               OR char_length(p_provider_message_id) > 512
               OR p_provider_message_id !~ '^[A-Za-z0-9._:-]+$'
               OR p_sender_e164 IS NULL
               OR p_sender_e164 !~ '^[0-9]{11,15}$'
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
            ON CONFLICT DO NOTHING;

            RETURN FOUND;
        END;
        $$;

        ALTER FUNCTION public.is_whatsapp_opt_out_message(TEXT, TEXT)
            OWNER TO consent_owner;
        ALTER FUNCTION public.record_verified_whatsapp_inbound(
            TEXT, TEXT, TEXT, TEXT, TIMESTAMPTZ
        ) OWNER TO consent_owner;
        REVOKE ALL ON FUNCTION
            public.is_whatsapp_opt_out_message(TEXT, TEXT)
            FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION
            public.is_whatsapp_opt_out_message(TEXT, TEXT)
            TO consent_runtime;
        """
    )


def downgrade() -> None:
    raise RuntimeError(
        "WhatsApp opt-out evidence and classification are forward-only"
    )
