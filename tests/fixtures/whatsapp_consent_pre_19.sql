INSERT INTO public.whatsapp_processed_messages (message_id, lead_id)
VALUES ('pre-consent-followup-trigger', 1);

INSERT INTO public.whatsapp_customer_followup_sequences (
    lead_id,
    sales_person_id,
    trigger_message_id,
    status
)
VALUES (
    1,
    1,
    'pre-consent-followup-trigger',
    'active'
);
