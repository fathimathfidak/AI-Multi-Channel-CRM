"""Complete customer-facing WhatsApp consent requests and decisions."""

from alembic import op


revision = "20261031_23"
down_revision = "20261031_22"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        GRANT REFERENCES (user_id)
        ON TABLE public.users
        TO consent_owner;
        GRANT CREATE ON SCHEMA public TO consent_owner
        """
    )
    op.execute(
        """
        SET ROLE consent_owner;

        ALTER TABLE public.whatsapp_consent_campaigns
            ADD COLUMN message_types TEXT,
            ADD COLUMN frequency_description TEXT,
            ADD COLUMN withdrawal_instructions TEXT,
            ADD COLUMN business_identity_review_reference TEXT,
            ADD COLUMN business_identity_reviewed_at TIMESTAMPTZ,
            ADD COLUMN business_identity_reviewed_by INTEGER
                REFERENCES public.users(user_id),
            ADD COLUMN required_materials_review_reference TEXT,
            ADD COLUMN required_materials_reviewed_at TIMESTAMPTZ,
            ADD COLUMN required_materials_reviewed_by INTEGER
                REFERENCES public.users(user_id),
            ADD CONSTRAINT ck_whatsapp_consent_campaign_message_details
                CHECK (
                    (message_types IS NULL OR btrim(message_types) <> '')
                    AND (
                        frequency_description IS NULL
                        OR btrim(frequency_description) <> ''
                    )
                    AND (
                        withdrawal_instructions IS NULL
                        OR btrim(withdrawal_instructions) <> ''
                    )
                ),
            ADD CONSTRAINT ck_whatsapp_consent_business_identity_review
                CHECK (
                    (
                        business_identity_review_reference IS NULL
                        AND business_identity_reviewed_at IS NULL
                        AND business_identity_reviewed_by IS NULL
                    )
                    OR
                    (
                        btrim(business_identity_review_reference) <> ''
                        AND business_identity_reviewed_at IS NOT NULL
                        AND business_identity_reviewed_by IS NOT NULL
                    )
                ),
            ADD CONSTRAINT ck_whatsapp_consent_required_materials_review
                CHECK (
                    (
                        required_materials_review_reference IS NULL
                        AND required_materials_reviewed_at IS NULL
                        AND required_materials_reviewed_by IS NULL
                    )
                    OR
                    (
                        btrim(required_materials_review_reference) <> ''
                        AND required_materials_reviewed_at IS NOT NULL
                        AND required_materials_reviewed_by IS NOT NULL
                    )
                )
        """
    )
    op.execute(
        """
        ALTER TABLE public.whatsapp_consent_requests
            ADD COLUMN initiated_by_user_id INTEGER
                REFERENCES public.users(user_id),
            ADD COLUMN request_source TEXT NOT NULL DEFAULT 'legacy',
            ADD CONSTRAINT ck_whatsapp_consent_request_source
                CHECK (request_source IN ('legacy', 'crm_manual_link'))
        """
    )
    op.execute(
        """
        ALTER TABLE public.whatsapp_consent_requests
            ALTER COLUMN request_source SET DEFAULT 'crm_manual_link'
        """
    )
    op.execute(
        """
        CREATE TABLE public.whatsapp_consent_customer_decisions (
            decision_id UUID PRIMARY KEY,
            request_id BIGINT NOT NULL UNIQUE
                REFERENCES public.whatsapp_consent_requests(request_id),
            decision TEXT NOT NULL
                CHECK (decision IN ('accepted', 'declined')),
            decided_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
        );

        CREATE FUNCTION public.trg_whatsapp_consent_campaign_workflow_rules()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog
        AS $$
        BEGIN
            IF TG_OP = 'UPDATE'
               AND OLD.status <> 'draft'
               AND ROW(
                    NEW.message_types,
                    NEW.frequency_description,
                    NEW.withdrawal_instructions,
                    NEW.business_identity_review_reference,
                    NEW.business_identity_reviewed_at,
                    NEW.business_identity_reviewed_by,
                    NEW.required_materials_review_reference,
                    NEW.required_materials_reviewed_at,
                    NEW.required_materials_reviewed_by
               ) IS DISTINCT FROM ROW(
                    OLD.message_types,
                    OLD.frequency_description,
                    OLD.withdrawal_instructions,
                    OLD.business_identity_review_reference,
                    OLD.business_identity_reviewed_at,
                    OLD.business_identity_reviewed_by,
                    OLD.required_materials_review_reference,
                    OLD.required_materials_reviewed_at,
                    OLD.required_materials_reviewed_by
               )
            THEN
                RAISE EXCEPTION
                    'Approved campaign message details are immutable';
            END IF;

            IF NEW.status IN ('approved', 'active')
               AND (
                    NEW.message_types IS NULL
                    OR btrim(NEW.message_types) = ''
                    OR NEW.frequency_description IS NULL
                    OR btrim(NEW.frequency_description) = ''
                    OR NEW.withdrawal_instructions IS NULL
                    OR btrim(NEW.withdrawal_instructions) = ''
                    OR NEW.business_identity_review_reference IS NULL
                    OR NEW.business_identity_reviewed_at IS NULL
                    OR NEW.business_identity_reviewed_by IS NULL
                    OR NEW.required_materials_review_reference IS NULL
                    OR NEW.required_materials_reviewed_at IS NULL
                    OR NEW.required_materials_reviewed_by IS NULL
               )
            THEN
                RAISE EXCEPTION
                    'Campaign requires message details and recorded identity review';
            END IF;

            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_whatsapp_consent_campaign_workflow_rules
        BEFORE INSERT OR UPDATE
        ON public.whatsapp_consent_campaigns
        FOR EACH ROW
        EXECUTE FUNCTION public.trg_whatsapp_consent_campaign_workflow_rules()
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.set_whatsapp_consent_campaign_message_details(
            p_campaign_id BIGINT,
            p_message_types TEXT,
            p_frequency_description TEXT,
            p_withdrawal_instructions TEXT,
            p_actor_user_id INTEGER
        )
        RETURNS BOOLEAN
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog
        AS $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM public.users
                WHERE user_id = p_actor_user_id
                  AND user_type_id = 1
                  AND status = 1
            ) THEN
                RAISE EXCEPTION
                    'Campaign message details require an active administrator';
            END IF;

            IF p_message_types IS NULL
               OR btrim(p_message_types) = ''
               OR p_frequency_description IS NULL
               OR btrim(p_frequency_description) = ''
               OR p_withdrawal_instructions IS NULL
               OR btrim(p_withdrawal_instructions) = ''
            THEN
                RAISE EXCEPTION
                    'Campaign message details must be supplied';
            END IF;

            UPDATE public.whatsapp_consent_campaigns
            SET message_types = btrim(p_message_types),
                frequency_description = btrim(p_frequency_description),
                withdrawal_instructions = btrim(p_withdrawal_instructions),
                updated_at = clock_timestamp()
            WHERE campaign_id = p_campaign_id
              AND status = 'draft';

            IF NOT FOUND THEN
                RAISE EXCEPTION
                    'Campaign is missing or no longer a draft';
            END IF;

            RETURN true;
        END;
        $$;

        CREATE FUNCTION public.record_whatsapp_campaign_identity_review(
            p_campaign_id BIGINT,
            p_evidence_reference TEXT,
            p_actor_user_id INTEGER
        )
        RETURNS BOOLEAN
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog
        AS $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM public.users
                WHERE user_id = p_actor_user_id
                  AND user_type_id = 1
                  AND status = 1
            ) THEN
                RAISE EXCEPTION
                    'Business identity review requires an active administrator';
            END IF;

            IF p_evidence_reference IS NULL
               OR btrim(p_evidence_reference) = ''
               OR char_length(p_evidence_reference) > 512
            THEN
                RAISE EXCEPTION
                    'Business identity review evidence reference is required';
            END IF;

            UPDATE public.whatsapp_consent_campaigns
            SET business_identity_review_reference =
                    btrim(p_evidence_reference),
                business_identity_reviewed_at = clock_timestamp(),
                business_identity_reviewed_by = p_actor_user_id,
                updated_at = clock_timestamp()
            WHERE campaign_id = p_campaign_id
              AND status = 'draft';

            IF NOT FOUND THEN
                RAISE EXCEPTION
                    'Campaign is missing or no longer a draft';
            END IF;

            RETURN true;
        END;
        $$;

        CREATE FUNCTION public.record_whatsapp_campaign_materials_review(
            p_campaign_id BIGINT,
            p_evidence_reference TEXT,
            p_actor_user_id INTEGER
        )
        RETURNS BOOLEAN
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog
        AS $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM public.users
                WHERE user_id = p_actor_user_id
                  AND user_type_id = 1
                  AND status = 1
            ) THEN
                RAISE EXCEPTION
                    'Required-materials review requires an active administrator';
            END IF;

            IF p_evidence_reference IS NULL
               OR btrim(p_evidence_reference) = ''
               OR char_length(p_evidence_reference) > 512
            THEN
                RAISE EXCEPTION
                    'Required-materials review evidence reference is required';
            END IF;

            UPDATE public.whatsapp_consent_campaigns
            SET required_materials_review_reference =
                    btrim(p_evidence_reference),
                required_materials_reviewed_at = clock_timestamp(),
                required_materials_reviewed_by = p_actor_user_id,
                updated_at = clock_timestamp()
            WHERE campaign_id = p_campaign_id
              AND status = 'draft';

            IF NOT FOUND THEN
                RAISE EXCEPTION
                    'Campaign is missing or no longer a draft';
            END IF;

            RETURN true;
        END;
        $$;
        """
    )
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
            actor_is_assigned_salesperson BOOLEAN;
            campaign_row public.whatsapp_consent_campaigns%ROWTYPE;
            lead_phone TEXT;
            new_request_id BIGINT;
        BEGIN
            SELECT EXISTS (
                SELECT 1
                FROM public.users
                WHERE user_id = p_actor_user_id
                  AND user_type_id = 1
                  AND status = 1
            ) INTO actor_is_admin;

            SELECT EXISTS (
                SELECT 1
                FROM public.users AS actor
                JOIN public.lead_assignments AS assignment
                  ON assignment.user_id = actor.user_id
                WHERE actor.user_id = p_actor_user_id
                  AND actor.user_type_id = 3
                  AND actor.status = 1
                  AND assignment.lead_id = p_lead_id
                  AND assignment.unassigned_at IS NULL
            ) INTO actor_is_assigned_salesperson;

            IF NOT actor_is_admin
               AND NOT actor_is_assigned_salesperson
            THEN
                RAISE EXCEPTION
                    'Consent request requires an administrator or assigned salesperson';
            END IF;

            IF p_external_request_id IS NULL
               OR p_phone_e164 !~ '^[0-9]{11,15}$'
               OR p_token_digest !~ '^[0-9a-f]{64}$'
               OR p_expires_at <= clock_timestamp()
               OR p_expires_at > clock_timestamp() + INTERVAL '24 hours'
            THEN
                RAISE EXCEPTION 'Invalid consent request metadata';
            END IF;

            SELECT campaign.*
            INTO campaign_row
            FROM public.whatsapp_consent_campaigns AS campaign
            WHERE campaign.campaign_id = p_campaign_id
            FOR SHARE;

            IF NOT FOUND
               OR campaign_row.status <> 'approved'
               OR campaign_row.message_types IS NULL
               OR campaign_row.frequency_description IS NULL
               OR campaign_row.withdrawal_instructions IS NULL
               OR campaign_row.business_identity_review_reference IS NULL
               OR campaign_row.business_identity_reviewed_at IS NULL
               OR campaign_row.business_identity_reviewed_by IS NULL
               OR campaign_row.required_materials_review_reference IS NULL
               OR campaign_row.required_materials_reviewed_at IS NULL
               OR campaign_row.required_materials_reviewed_by IS NULL
            THEN
                RAISE EXCEPTION
                    'Consent request requires a fully reviewed approved campaign';
            END IF;

            SELECT lead.phone
            INTO lead_phone
            FROM public.leads AS lead
            WHERE lead.lead_id = p_lead_id;

            IF NOT FOUND
               OR lead_phone IS NULL
               OR regexp_replace(lead_phone, '[^0-9]', '', 'g') <>
                    p_phone_e164
            THEN
                RAISE EXCEPTION
                    'Consent request phone does not match lead phone';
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

        CREATE FUNCTION public.decide_whatsapp_consent_request(
            p_token_digest TEXT,
            p_decision TEXT
        )
        RETURNS TEXT
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog
        AS $$
        DECLARE
            request_row public.whatsapp_consent_requests%ROWTYPE;
            prior_decision TEXT;
            acceptance_result TEXT;
        BEGIN
            IF p_token_digest !~ '^[0-9a-f]{64}$'
               OR p_decision NOT IN ('accepted', 'declined')
            THEN
                RETURN 'invalid_request';
            END IF;

            SELECT request.*
            INTO request_row
            FROM public.whatsapp_consent_requests AS request
            WHERE request.token_digest = p_token_digest
            FOR UPDATE;

            IF NOT FOUND THEN
                RETURN 'invalid_request';
            END IF;

            SELECT decision.decision
            INTO prior_decision
            FROM public.whatsapp_consent_customer_decisions AS decision
            WHERE decision.request_id = request_row.request_id;

            IF FOUND THEN
                IF prior_decision = p_decision THEN
                    RETURN 'already_' || prior_decision;
                END IF;
                RETURN 'already_' || prior_decision;
            END IF;

            IF request_row.status = 'accepted' THEN
                RETURN 'already_accepted';
            ELSIF request_row.status = 'expired'
                  OR request_row.expires_at <= clock_timestamp()
            THEN
                IF request_row.status = 'issued' THEN
                    UPDATE public.whatsapp_consent_requests
                    SET status = 'expired',
                        updated_at = clock_timestamp()
                    WHERE request_id = request_row.request_id;
                END IF;
                RETURN 'expired';
            END IF;

            IF NOT EXISTS (
                SELECT 1
                FROM public.whatsapp_consent_campaigns AS campaign
                WHERE campaign.campaign_id = request_row.campaign_id
                  AND campaign.status = 'approved'
                  AND campaign.message_types IS NOT NULL
                  AND campaign.frequency_description IS NOT NULL
                  AND campaign.withdrawal_instructions IS NOT NULL
                  AND campaign.business_identity_review_reference IS NOT NULL
                  AND campaign.required_materials_review_reference IS NOT NULL
            ) THEN
                RETURN 'campaign_unavailable';
            END IF;

            IF p_decision = 'declined' THEN
                INSERT INTO public.whatsapp_consent_customer_decisions (
                    decision_id,
                    request_id,
                    decision,
                    decided_at
                )
                VALUES (
                    gen_random_uuid(),
                    request_row.request_id,
                    'declined',
                    clock_timestamp()
                );
                RETURN 'declined';
            END IF;

            acceptance_result :=
                public.accept_whatsapp_consent_request(
                    request_row.request_id,
                    p_token_digest
                );
            IF acceptance_result <> 'accepted' THEN
                RETURN acceptance_result;
            END IF;

            SELECT request.*
            INTO request_row
            FROM public.whatsapp_consent_requests AS request
            WHERE request.request_id = request_row.request_id;

            INSERT INTO public.whatsapp_consent_customer_decisions (
                decision_id,
                request_id,
                decision,
                decided_at
            )
            VALUES (
                gen_random_uuid(),
                request_row.request_id,
                'accepted',
                request_row.accepted_at
            );

            RETURN 'accepted';
        END;
        $$;
        RESET ROLE;
        """
    )
    op.execute(
        """
        SET ROLE consent_owner;

        ALTER TABLE public.whatsapp_consent_campaigns
            OWNER TO consent_owner;
        ALTER TABLE public.whatsapp_consent_requests
            OWNER TO consent_owner;
        ALTER TABLE public.whatsapp_consent_customer_decisions
            OWNER TO consent_owner;

        ALTER FUNCTION
            public.trg_whatsapp_consent_campaign_workflow_rules()
            OWNER TO consent_owner;
        ALTER FUNCTION public.set_whatsapp_consent_campaign_message_details(
            BIGINT, TEXT, TEXT, TEXT, INTEGER
        ) OWNER TO consent_owner;
        ALTER FUNCTION public.record_whatsapp_campaign_identity_review(
            BIGINT, TEXT, INTEGER
        ) OWNER TO consent_owner;
        ALTER FUNCTION public.record_whatsapp_campaign_materials_review(
            BIGINT, TEXT, INTEGER
        ) OWNER TO consent_owner;
        ALTER FUNCTION public.create_whatsapp_consent_request(
            UUID, INTEGER, BIGINT, TEXT, TEXT, TIMESTAMPTZ, INTEGER
        ) OWNER TO consent_owner;
        ALTER FUNCTION public.decide_whatsapp_consent_request(TEXT, TEXT)
            OWNER TO consent_owner;

        REVOKE ALL ON
            public.whatsapp_consent_customer_decisions
            FROM PUBLIC, consent_runtime;
        GRANT SELECT ON
            public.whatsapp_consent_customer_decisions
            TO consent_runtime;

        REVOKE ALL ON FUNCTION
            public.trg_whatsapp_consent_campaign_workflow_rules(),
            public.set_whatsapp_consent_campaign_message_details(
                BIGINT, TEXT, TEXT, TEXT, INTEGER
            ),
            public.record_whatsapp_campaign_identity_review(
                BIGINT, TEXT, INTEGER
            ),
            public.record_whatsapp_campaign_materials_review(
                BIGINT, TEXT, INTEGER
            ),
            public.create_whatsapp_consent_request(
                UUID, INTEGER, BIGINT, TEXT, TEXT, TIMESTAMPTZ, INTEGER
            ),
            public.accept_whatsapp_consent_request(BIGINT, TEXT),
            public.decide_whatsapp_consent_request(TEXT, TEXT)
            FROM PUBLIC, consent_runtime;

        GRANT EXECUTE ON FUNCTION
            public.set_whatsapp_consent_campaign_message_details(
                BIGINT, TEXT, TEXT, TEXT, INTEGER
            ),
            public.record_whatsapp_campaign_identity_review(
                BIGINT, TEXT, INTEGER
            ),
            public.record_whatsapp_campaign_materials_review(
                BIGINT, TEXT, INTEGER
            ),
            public.create_whatsapp_consent_request(
                UUID, INTEGER, BIGINT, TEXT, TEXT, TIMESTAMPTZ, INTEGER
            ),
            public.decide_whatsapp_consent_request(TEXT, TEXT)
            TO consent_runtime;

        RESET ROLE;
        GRANT SELECT ON public.lead_assignments TO consent_owner;
        REVOKE CREATE ON SCHEMA public FROM consent_owner;
        """
    )


def downgrade() -> None:
    raise RuntimeError(
        "Customer WhatsApp consent evidence is forward-only"
    )
