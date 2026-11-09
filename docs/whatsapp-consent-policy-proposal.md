# WhatsApp consent policy proposal — PENDING APPROVAL

**Status: DRAFT ONLY. Not legal advice, not an approved policy, and not
permission to activate WhatsApp automation.** No business identity, campaign
purpose, contact details, retention period, template, or legal approval is
asserted here.

## Proposed customer-facing wording

> **[APPROVED BUSINESS DISPLAY NAME]** would like to send you WhatsApp
> messages about **[SPECIFIC CAMPAIGN PURPOSE]**. These messages may include
> **[SPECIFIC MESSAGE TYPES]** and will be sent **[MAXIMUM FREQUENCY AND
> DURATION]**. Reply **STOP** to stop WhatsApp messages. You may also contact
> **[APPROVED SUPPORT CONTACT]** to ask a question or withdraw your consent.
> Select “I agree” only if you want to receive these messages.

Every bracketed value must be supplied and approved by the authorized owner.
The campaign's configured business name, purpose, message types, frequency,
withdrawal instructions, wording version, and exact wording must match what
the customer sees. Do not publish this draft with placeholders or treat a CRM
review reference as independent identity verification or legal approval.

The current form separately displays those disclosures, the exact versioned
wording, the phone confirmation, an unchecked affirmative checkbox, and a
decline action. Global `STOP` is currently recorded separately from
campaign-specific consent.

## Proposed evidence-retention policy

**Proposed policy, period PENDING APPROVAL:** retain only the minimum
information needed to establish the campaign disclosure shown, its version
and hash, the customer's affirmative or declined decision and timestamp, the
canonical phone binding, and any staff revocation evidence. Restrict access to
authorized operators; audit administrative access and reconciliation; protect
evidence references and backups; and delete or irreversibly anonymize records
when the approved retention schedule expires, subject to any legal hold or
other owner-approved requirement.

No retention duration is proposed as a fact. The current schema stores
consent/revocation evidence and does not implement a general retention or
deletion job. Do not promise customers a period until a retention owner has
approved the schedule and the implementation can enforce it.

## Required authorized approvals

1. Business/legal owner: verified legal entity and customer-facing display
   name, contact channel, and authority to message.
2. Campaign owner: specific purpose, message types, frequency cap and
   duration, audience, and campaign end conditions.
3. Policy/legal owner: final wording, supported withdrawal language and STOP
   scope, applicable jurisdictions, and any claims about consent or service.
4. Privacy/data-retention owner: evidence fields, access controls, retention
   duration, deletion/anonymization procedure, legal holds, and backup expiry.
5. Messaging owner: exact Meta template names, languages, approval status,
   parameter positions/mappings, and Meta account/number association for each
   stage that may send outside the service window.
6. Authorized policy owner: whether a later customer-form grant clears a
   campaign staff revocation and whether an unresolved campaign revocation
   should suppress First Auto Reply across other purposes.
7. Operations/security owner: database roles, migration approval, monitoring,
   incident contacts, and staged activation authorization.

Campaign activation and automatic messaging remain blocked until the required
fields, evidence, and approvals are present. Approval records are internal
workflow evidence; they do not themselves establish legal validity.
