"""Add a canonical WhatsApp identity column without backfilling legacy leads."""

from alembic import op
import sqlalchemy as sa


revision = "20261102_26"
down_revision = "20261101_25"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "leads",
        sa.Column("canonical_phone", sa.String(length=16), nullable=True),
        schema="public",
    )
    op.create_check_constraint(
        "ck_leads_canonical_phone_e164_syntax",
        "leads",
        "canonical_phone IS NULL OR "
        "canonical_phone ~ '^\\+[1-9][0-9]{1,14}$'",
        schema="public",
    )
    op.create_index(
        "uq_leads_canonical_phone",
        "leads",
        ["canonical_phone"],
        unique=True,
        schema="public",
        postgresql_where=sa.text("canonical_phone IS NOT NULL"),
    )
    op.execute(
        """
        ALTER TABLE public.whatsapp_processed_messages
            DROP CONSTRAINT ck_whatsapp_processed_message_sender,
            ADD CONSTRAINT ck_whatsapp_processed_message_sender
                CHECK (
                    sender_e164 IS NULL
                    OR sender_e164 ~ '^[1-9][0-9]{1,14}$'
                );

        ALTER TABLE public.whatsapp_consent_staff_evidence
            DROP CONSTRAINT ck_whatsapp_consent_staff_evidence_phone,
            ADD CONSTRAINT ck_whatsapp_consent_staff_evidence_phone
                CHECK (phone_e164 ~ '^[1-9][0-9]{1,14}$');

        ALTER TABLE public.whatsapp_consent_requests
            DROP CONSTRAINT ck_whatsapp_consent_request_phone,
            ADD CONSTRAINT ck_whatsapp_consent_request_phone
                CHECK (phone_e164 ~ '^[1-9][0-9]{1,14}$');

        ALTER TABLE public.whatsapp_consent_events
            DROP CONSTRAINT ck_whatsapp_consent_event_phone,
            ADD CONSTRAINT ck_whatsapp_consent_event_phone
                CHECK (phone_e164 ~ '^[1-9][0-9]{1,14}$');

        ALTER TABLE public.whatsapp_consent_global_opt_outs
            DROP CONSTRAINT ck_whatsapp_consent_global_opt_out_phone,
            ADD CONSTRAINT ck_whatsapp_consent_global_opt_out_phone
                CHECK (phone_e164 ~ '^[1-9][0-9]{1,14}$')
        """
    )
    op.execute(
        """
        GRANT CREATE ON SCHEMA public TO consent_owner;
        SET ROLE consent_owner;
        DO $$
        DECLARE
            function_definition TEXT;
            function_signature REGPROCEDURE;
        BEGIN
            function_signature :=
                'public.record_verified_whatsapp_inbound(text,text,text,text,timestamp with time zone)'::REGPROCEDURE;
            function_definition := pg_get_functiondef(function_signature);
            IF position('^[0-9]{11,15}$' IN function_definition) = 0 THEN
                RAISE EXCEPTION
                    'Unexpected inbound sender validation definition';
            END IF;
            EXECUTE replace(
                function_definition,
                '^[0-9]{11,15}$',
                '^[1-9][0-9]{1,14}$'
            );

            function_signature :=
                'public.create_whatsapp_consent_request(uuid,integer,bigint,text,text,timestamp with time zone,integer)'::REGPROCEDURE;
            function_definition := pg_get_functiondef(function_signature);
            IF position('SELECT lead.phone' IN function_definition) = 0
               OR position('^[0-9]{11,15}$' IN function_definition) = 0
            THEN
                RAISE EXCEPTION
                    'Unexpected consent request definition';
            END IF;
            function_definition := replace(
                function_definition,
                'SELECT lead.phone',
                'SELECT lead.canonical_phone'
            );
            function_definition := replace(
                function_definition,
                '^[0-9]{11,15}$',
                '^[1-9][0-9]{1,14}$'
            );
            EXECUTE function_definition;

            function_signature :=
                'public.create_whatsapp_consent_staff_evidence(uuid,text,integer,bigint,text,integer,text,text,text)'::REGPROCEDURE;
            function_definition := pg_get_functiondef(function_signature);
            IF position('SELECT lead.phone' IN function_definition) = 0 THEN
                RAISE EXCEPTION
                    'Unexpected staff evidence definition';
            END IF;
            EXECUTE replace(
                function_definition,
                'SELECT lead.phone',
                'SELECT lead.canonical_phone'
            );

            function_signature :=
                'public.trg_whatsapp_consent_event_validate()'::REGPROCEDURE;
            function_definition := pg_get_functiondef(function_signature);
            IF position('SELECT lead.phone' IN function_definition) = 0 THEN
                RAISE EXCEPTION
                    'Unexpected consent event validation definition';
            END IF;
            EXECUTE replace(
                function_definition,
                'SELECT lead.phone',
                'SELECT lead.canonical_phone'
            );

            function_signature :=
                'public.link_verified_whatsapp_message(text,integer)'::REGPROCEDURE;
            function_definition := pg_get_functiondef(function_signature);
            IF position('SELECT lead.phone' IN function_definition) = 0 THEN
                RAISE EXCEPTION
                    'Unexpected verified message linking definition';
            END IF;
            EXECUTE replace(
                function_definition,
                'SELECT lead.phone',
                'SELECT lead.canonical_phone'
            );
        END;
        $$;
        RESET ROLE;
        REVOKE CREATE ON SCHEMA public FROM consent_owner
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.enforce_lead_canonical_phone()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog
        AS $$
        BEGIN
            IF NEW.phone IS DISTINCT FROM NEW.canonical_phone THEN
                RAISE EXCEPTION
                    'Lead phone must equal its canonical E.164 identity';
            END IF;
            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_leads_canonical_phone_required
        BEFORE INSERT OR UPDATE OF phone, canonical_phone
        ON public.leads
        FOR EACH ROW
        EXECUTE FUNCTION public.enforce_lead_canonical_phone()
        """
    )


def downgrade() -> None:
    raise RuntimeError(
        "Canonical WhatsApp phone identities are forward-only; "
        "dropping the column would discard identity data."
    )
