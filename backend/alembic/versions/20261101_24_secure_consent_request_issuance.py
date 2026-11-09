"""Authorize and bind customer consent requests at the database boundary."""

from alembic import op


revision = "20261101_24"
down_revision = "20261031_23"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("GRANT CREATE ON SCHEMA public TO consent_owner")
    op.execute(
        """
        SET ROLE consent_owner;

        CREATE OR REPLACE FUNCTION public.create_whatsapp_consent_request(
            p_external_request_id UUID,
            p_lead_id INTEGER,
            p_campaign_id BIGINT,
            p_phone_e164 TEXT,
            p_token_digest TEXT,
            p_expires_at TIMESTAMPTZ,
            p_actor_user_id INTEGER
        )
        RETURNS BIGINT
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog
        AS $$
        DECLARE
            actor_is_admin BOOLEAN;
            actor_is_salesperson BOOLEAN;
            campaign_row public.whatsapp_consent_campaigns%ROWTYPE;
            lead_phone TEXT;
            new_request_id BIGINT;
        BEGIN
            SELECT user_type_id = 1 AND status = 1,
                   user_type_id = 3 AND status = 1
            INTO actor_is_admin, actor_is_salesperson
            FROM public.users
            WHERE user_id = p_actor_user_id;

            IF actor_is_admin IS DISTINCT FROM true
               AND (
                    actor_is_salesperson IS DISTINCT FROM true
                    OR NOT EXISTS (
                        SELECT 1
                        FROM public.lead_assignments AS assignment
                        WHERE assignment.lead_id = p_lead_id
                          AND assignment.user_id = p_actor_user_id
                          AND assignment.unassigned_at IS NULL
                    )
               )
            THEN
                RAISE EXCEPTION
                    'Consent request creation requires an active administrator or assigned salesperson';
            END IF;

            SELECT campaign.*
            INTO campaign_row
            FROM public.whatsapp_consent_campaigns AS campaign
            WHERE campaign.campaign_id = p_campaign_id
            FOR SHARE;

            IF NOT FOUND OR campaign_row.status <> 'approved' THEN
                RAISE EXCEPTION 'Consent request requires approved campaign';
            END IF;

            SELECT lead.phone
            INTO lead_phone
            FROM public.leads AS lead
            WHERE lead.lead_id = p_lead_id;

            IF NOT FOUND
               OR lead_phone IS NULL
               OR p_phone_e164 !~ '^[0-9]{11,15}$'
               OR regexp_replace(
                    regexp_replace(trim(lead_phone), '^\\+', ''),
                    '[^0-9]', '', 'g'
               ) <> p_phone_e164
            THEN
                RAISE EXCEPTION
                    'Consent request phone does not match the lead';
            END IF;

            INSERT INTO public.whatsapp_consent_requests (
                external_request_id,
                lead_id,
                campaign_id,
                phone_e164,
                consent_text_version,
                consent_text_hash,
                token_digest,
                expires_at,
                initiated_by_user_id,
                request_source
            )
            VALUES (
                p_external_request_id,
                p_lead_id,
                p_campaign_id,
                p_phone_e164,
                campaign_row.consent_text_version,
                campaign_row.consent_text_hash,
                p_token_digest,
                p_expires_at,
                p_actor_user_id,
                'crm_manual_link'
            )
            RETURNING request_id INTO new_request_id;

            RETURN new_request_id;
        END;
        $$;
        RESET ROLE;
        """
    )
    op.execute("REVOKE CREATE ON SCHEMA public FROM consent_owner")


def downgrade() -> None:
    raise RuntimeError(
        "Customer consent request authorization is forward-only"
    )
