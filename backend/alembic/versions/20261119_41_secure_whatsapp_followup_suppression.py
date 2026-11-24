"""Secure and reconcile WhatsApp follow-up suppression functions."""

from alembic import op


revision = "20261119_41"
down_revision = "20261117_40"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        DO $migration_preconditions$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_roles WHERE rolname = 'consent_owner'
            ) OR NOT EXISTS (
                SELECT 1 FROM pg_roles WHERE rolname = 'consent_runtime'
            ) THEN
                RAISE EXCEPTION
                    'Provision consent_owner and consent_runtime before migration';
            END IF;

            IF EXISTS (
                SELECT 1
                FROM pg_roles
                WHERE rolname IN ('consent_owner', 'consent_runtime')
                  AND (
                      rolsuper
                      OR rolcreatedb
                      OR rolcreaterole
                      OR rolcanlogin
                      OR rolbypassrls
                      OR NOT rolinherit
                  )
            ) THEN
                RAISE EXCEPTION
                    'Consent roles must be non-login least-privilege roles';
            END IF;

            IF NOT pg_has_role(current_user, 'consent_owner', 'MEMBER') THEN
                RAISE EXCEPTION
                    'Migration role must be a member of consent_owner';
            END IF;

            IF pg_has_role('consent_runtime', 'consent_owner', 'MEMBER') THEN
                RAISE EXCEPTION
                    'consent_runtime must not be a member of consent_owner';
            END IF;

            IF EXISTS (
                SELECT 1 FROM pg_roles WHERE rolname = 'crm_app'
            ) AND pg_has_role('crm_app', 'consent_owner', 'MEMBER') THEN
                RAISE EXCEPTION
                    'crm_app must not be a member of consent_owner';
            END IF;

            IF has_schema_privilege('consent_owner', 'public', 'CREATE') THEN
                RAISE EXCEPTION
                    'Remove the pre-existing consent_owner CREATE grant before migration';
            END IF;

            IF NOT EXISTS (
                SELECT 1
                FROM pg_class AS relation
                JOIN pg_namespace AS schema
                    ON schema.oid = relation.relnamespace
                WHERE schema.nspname = 'public'
                  AND relation.relname = 'whatsapp_processed_messages'
            ) THEN
                RAISE EXCEPTION
                    'whatsapp_processed_messages is missing';
            END IF;

            IF NOT EXISTS (
                SELECT 1
                FROM pg_class AS relation
                JOIN pg_namespace AS schema
                    ON schema.oid = relation.relnamespace
                WHERE schema.nspname = 'public'
                  AND relation.relname = 'whatsapp_processed_messages'
                  AND relation.relowner = (
                      SELECT oid FROM pg_roles WHERE rolname = 'consent_owner'
                  )
            ) THEN
                IF EXISTS (
                    SELECT 1
                    FROM pg_roles
                    WHERE rolname = current_user AND rolsuper
                ) THEN
                    EXECUTE
                        'ALTER TABLE public.whatsapp_processed_messages OWNER TO consent_owner';
                ELSE
                    RAISE EXCEPTION
                        'A DBA must transfer whatsapp_processed_messages to consent_owner before migration';
                END IF;
            END IF;

            IF NOT EXISTS (
                SELECT 1
                FROM pg_attribute
                WHERE attrelid =
                    'public.whatsapp_processed_messages'::regclass
                  AND attname = 'whatsapp_connection_id'
                  AND NOT attisdropped
            ) THEN
                RAISE EXCEPTION
                    'whatsapp_connection_id must exist before migration';
            END IF;
        END;
        $migration_preconditions$;

        GRANT CREATE ON SCHEMA public TO consent_owner;
        SET ROLE consent_owner;

        CREATE OR REPLACE FUNCTION
            public.is_whatsapp_followup_not_interested(
                p_message_type TEXT,
                p_message_text TEXT
            )
        RETURNS BOOLEAN
        LANGUAGE SQL
        IMMUTABLE
        PARALLEL SAFE
        SET search_path = pg_catalog
        AS $function$
            SELECT p_message_type = 'text'
               AND p_message_text IS NOT NULL
               AND regexp_replace(
                   lower(btrim(p_message_text)),
                   '[[:space:]]+',
                   ' ',
                   'g'
               ) ~
                   '^(no[, ]+)?(i am |i''m )?not interested( in (this|your offer))?([, ]+(thanks?|thank you))?[.! ]*$'
        $function$;

        CREATE OR REPLACE FUNCTION
            public.is_whatsapp_followup_reengagement(
                p_message_type TEXT,
                p_message_text TEXT
            )
        RETURNS BOOLEAN
        LANGUAGE SQL
        IMMUTABLE
        PARALLEL SAFE
        SET search_path = pg_catalog
        AS $function$
            SELECT p_message_type = 'text'
               AND p_message_text IS NOT NULL
               AND regexp_replace(
                   lower(btrim(p_message_text)),
                   '[[:space:]]+',
                   ' ',
                   'g'
               ) ~
                   '^(i am interested|i''m interested|tell me more|please contact me|please follow up|i''d like to know more|i would like to know more|let''s proceed|lets proceed)[.! ]*$'
        $function$;

        CREATE OR REPLACE FUNCTION
            public.record_whatsapp_followup_not_interested(
                p_source_message_id TEXT,
                p_message_text TEXT
            )
        RETURNS BOOLEAN
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog
        AS $function$
        DECLARE
            message_row public.whatsapp_processed_messages%ROWTYPE;
        BEGIN
            SELECT message.*
            INTO message_row
            FROM public.whatsapp_processed_messages AS message
            WHERE message.message_id = p_source_message_id
            FOR SHARE;

            IF NOT FOUND
               OR message_row.direction IS DISTINCT FROM 'inbound'
               OR message_row.lead_id IS NULL
               OR message_row.signature_verified IS DISTINCT FROM true
               OR message_row.message_type IS DISTINCT FROM 'text'
               OR message_row.opt_out_detected IS DISTINCT FROM false
               OR message_row.message_content_sha256 IS NULL
               OR message_row.message_content_sha256 IS DISTINCT FROM
                    encode(
                        consent_crypto.digest(
                            convert_to(p_message_text, 'UTF8'),
                            'sha256'
                        ),
                        'hex'
                    )
               OR NOT public.is_whatsapp_followup_not_interested(
                    message_row.message_type,
                    p_message_text
               )
            THEN
                RETURN false;
            END IF;

            INSERT INTO public.whatsapp_customer_followup_suppressions (
                lead_id,
                source_message_id,
                status,
                suppressed_at
            )
            VALUES (
                message_row.lead_id,
                message_row.message_id,
                'active',
                COALESCE(
                    message_row.provider_event_at,
                    message_row.ingested_at
                )
            )
            ON CONFLICT DO NOTHING;

            RETURN FOUND;
        END;
        $function$;

        CREATE OR REPLACE FUNCTION
            public.clear_whatsapp_followup_suppression(
                p_lead_id INTEGER,
                p_source_message_id TEXT,
                p_message_text TEXT
            )
        RETURNS BOOLEAN
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog
        AS $function$
        DECLARE
            message_row public.whatsapp_processed_messages%ROWTYPE;
            event_at TIMESTAMPTZ;
            changed_id BIGINT;
        BEGIN
            SELECT message.*
            INTO message_row
            FROM public.whatsapp_processed_messages AS message
            WHERE message.message_id = p_source_message_id
              AND message.lead_id = p_lead_id
              AND message.direction = 'inbound'
              AND message.signature_verified IS TRUE
              AND message.message_type = 'text'
              AND message.opt_out_detected IS FALSE
              AND message.message_content_sha256 = encode(
                  consent_crypto.digest(
                      convert_to(p_message_text, 'UTF8'),
                      'sha256'
                  ),
                  'hex'
              )
              AND public.is_whatsapp_followup_reengagement(
                  message.message_type,
                  p_message_text
              )
            FOR SHARE;

            IF NOT FOUND THEN
                RETURN false;
            END IF;

            event_at := COALESCE(
                message_row.provider_event_at,
                message_row.ingested_at
            );
            IF event_at IS NULL THEN
                RETURN false;
            END IF;

            UPDATE public.whatsapp_customer_followup_suppressions
            SET status = 'cleared',
                cleared_at = event_at,
                clear_reason = 'customer_reengaged'
            WHERE lead_id = p_lead_id
              AND status = 'active'
              AND suppressed_at < event_at
            RETURNING suppression_id INTO changed_id;

            RETURN changed_id IS NOT NULL;
        END;
        $function$;

        CREATE OR REPLACE FUNCTION
            public.admin_reset_whatsapp_followup_suppression(
                p_lead_id INTEGER,
                p_admin_user_id INTEGER
            )
        RETURNS BOOLEAN
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog
        AS $function$
        DECLARE
            changed_id BIGINT;
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM public.users AS admin
                WHERE admin.user_id = p_admin_user_id
                  AND admin.user_type_id = 1
                  AND admin.status = 1
            ) THEN
                RAISE EXCEPTION 'An active CRM Admin is required';
            END IF;

            UPDATE public.whatsapp_customer_followup_suppressions
            SET status = 'cleared',
                cleared_at = clock_timestamp(),
                clear_reason = 'admin_reset',
                cleared_by = p_admin_user_id
            WHERE lead_id = p_lead_id
              AND status = 'active'
            RETURNING suppression_id INTO changed_id;

            RETURN changed_id IS NOT NULL;
        END;
        $function$;

        REVOKE ALL ON
            public.whatsapp_customer_followup_suppressions
            FROM PUBLIC, consent_runtime;
        GRANT SELECT ON
            public.whatsapp_customer_followup_suppressions
            TO consent_runtime;

        REVOKE ALL ON public.whatsapp_processed_messages
            FROM PUBLIC, consent_runtime;
        GRANT SELECT ON public.whatsapp_processed_messages
            TO consent_runtime;
        GRANT INSERT (message_id, received_at)
            ON public.whatsapp_processed_messages TO consent_runtime;
        GRANT UPDATE (whatsapp_connection_id)
            ON public.whatsapp_processed_messages TO consent_runtime;

        REVOKE ALL ON FUNCTION
            public.is_whatsapp_followup_not_interested(TEXT, TEXT),
            public.is_whatsapp_followup_reengagement(TEXT, TEXT),
            public.record_whatsapp_followup_not_interested(TEXT, TEXT),
            public.clear_whatsapp_followup_suppression(INTEGER, TEXT, TEXT),
            public.admin_reset_whatsapp_followup_suppression(INTEGER, INTEGER)
            FROM PUBLIC, consent_runtime;
        GRANT EXECUTE ON FUNCTION
            public.record_whatsapp_followup_not_interested(TEXT, TEXT),
            public.clear_whatsapp_followup_suppression(
                INTEGER, TEXT, TEXT
            ),
            public.admin_reset_whatsapp_followup_suppression(INTEGER, INTEGER)
            TO consent_runtime;

        DROP FUNCTION IF EXISTS
            public.record_whatsapp_followup_not_interested(TEXT);
        DROP FUNCTION IF EXISTS
            public.clear_whatsapp_followup_suppression(INTEGER, TEXT);

        RESET ROLE;
        REVOKE CREATE ON SCHEMA public FROM consent_owner;

        DO $schema_privilege_postcondition$
        BEGIN
            IF has_schema_privilege(
                'consent_owner',
                'public',
                'CREATE'
            ) THEN
                RAISE EXCEPTION
                    'consent_owner CREATE privilege remains on public';
            END IF;
        END;
        $schema_privilege_postcondition$;

        DO $runtime_privilege_postcondition$
        BEGIN
            IF NOT has_table_privilege(
                'consent_runtime',
                'public.whatsapp_processed_messages',
                'SELECT'
            ) OR NOT has_column_privilege(
                'consent_runtime',
                'public.whatsapp_processed_messages',
                'message_id',
                'INSERT'
            ) OR NOT has_column_privilege(
                'consent_runtime',
                'public.whatsapp_processed_messages',
                'received_at',
                'INSERT'
            ) OR NOT has_column_privilege(
                'consent_runtime',
                'public.whatsapp_processed_messages',
                'whatsapp_connection_id',
                'UPDATE'
            ) OR has_table_privilege(
                'consent_runtime',
                'public.whatsapp_processed_messages',
                'DELETE'
            ) OR has_column_privilege(
                'consent_runtime',
                'public.whatsapp_processed_messages',
                'message_content_sha256',
                'UPDATE'
            ) THEN
                RAISE EXCEPTION
                    'whatsapp_processed_messages runtime privileges are not selective';
            END IF;
        END;
        $runtime_privilege_postcondition$;
        """
    )


def downgrade() -> None:
    raise RuntimeError(
        "WhatsApp follow-up security reconciliation is forward-only"
    )
