# WhatsApp revocation and automatic-message policy decision

**Status: implementation behavior is described below; unresolved cross-purpose
policy is PENDING POLICY OWNER APPROVAL.** This is not a legal opinion or a
change to customer-facing policy. Global STOP, campaign consent, and staff
revocation remain distinct inputs.

## Current behavior verified in source

| Signal | Current scope and effect | What a later customer consent does |
|---|---|---|
| Campaign customer consent | Follow-up eligibility requires a valid grant for the sequence's campaign, matching the customer identity and current campaign requirements. | A valid later grant is campaign-specific; it does not grant another campaign. |
| Campaign staff revocation | Campaign follow-ups are blocked while an applicable campaign-scoped staff revocation remains unresolved. | A later valid customer grant for that same campaign resolves the earlier revocation under current permission ordering. It does not resolve a different campaign's revocation. |
| Global STOP | Stored separately from campaign consent. Follow-up permission checks the global opt-out state and the order of later customer-granted consent. | A later valid campaign grant can supersede an earlier STOP for that campaign in follow-up permission evaluation; the STOP evidence is not erased. |
| First Auto Reply | The webhook checks for a global STOP and separately suppresses the reply when any campaign-scoped staff revocation for the canonical customer remains unresolved. It checks before claim and again before send. A later customer grant resolves the revocation only for its own campaign. | A grant for campaign A does not resolve an unresolved staff revocation for campaign B, so the First Auto Reply remains suppressed. Current global STOP handling is conservative and remains a suppression for this auto-reply path. |
| Manual salesperson message | Uses manual-send authorization, active assignment, canonical phone identity, consent/policy, and service-window/template rules applicable to that send path. The current implementation does not globally convert a campaign staff revocation into a block on all manual messages. | A staff revocation does not itself grant or revoke manual-send authorization; the separate manual-send checks still apply. |

These are source-level behavior statements, not claims about production data
or approval. Existing test fixtures cover campaign revocation, later
same-campaign consent, global STOP, First Auto Reply suppression, and the
manual-send authorization path.

## Policy comparison and decision needed

1. **Campaign-specific revocation** is narrow and auditable: it prevents
   automatic messages for the campaign it identifies. The code currently
   keeps this separate from other campaigns for follow-up eligibility.
2. **Global STOP** is broader customer intent. It is not the same database
   event as a campaign grant or staff revocation. A later affirmative
   campaign-specific consent can supersede earlier STOP for follow-up
   eligibility, but cannot delete the STOP evidence. Whether that later
   consent is sufficient to restore all WhatsApp automation must be approved
   by the policy owner.
3. **First Auto Reply** is not a campaign follow-up. Its current conservative
   policy treats any unresolved campaign staff revocation for the customer as
   a suppression, even if the arriving message is unrelated to that campaign.
   This is broader than follow-up's campaign-specific revocation check.
4. **Unrelated campaign purposes** must not be silently grouped. The current
   First Auto Reply rule is broad for staff revocations; the follow-up rule is
   campaign-scoped. The repository does not establish an approved policy
   requiring either broader cross-purpose suppression or narrower
   purpose-only suppression.
5. **Later valid consent** resolves an earlier staff revocation only in the
   same campaign under current logic. Whether explicit later consent for a
   different purpose may restore First Auto Reply or another automation is
   unresolved.

### Conservative recommendation — pending decision

Until an authorized owner decides otherwise, retain the current behavior:

- Honor global STOP for automatic sends; require a later, valid and
  purpose-specific customer action before any policy-authorized reactivation.
- Never infer permission in one campaign from consent in another.
- Continue suppressing First Auto Reply when any campaign staff revocation is
  unresolved for that customer.
- Do not broaden campaign revocations to manual salesperson messages without
  an approved policy and corresponding authorization change.
- Keep both automation flags false until the scope and customer-facing
  explanation are approved.

This recommendation is intentionally cautious and is **not** a policy
approval. Do not silently narrow the First Auto Reply check or silently
broaden revocation to all manual interactions.

## Required policy-owner decision record

The authorized business/policy owner must document:

- Whether staff revocation is limited to the named campaign or applies to
  other purposes, including First Auto Reply.
- Whether First Auto Reply may be sent after an unrelated incoming customer
  message when any campaign staff revocation exists.
- Which explicit customer action can supersede a global STOP, for which
  purposes, and how consent recency is established.
- Whether and how staff revocation affects manual salesperson messages,
  service replies, or other automatic messages.
- The exact customer-facing withdrawal instructions and audit/retention
  requirements.

Record decision owner, date, scope, rationale, evidence reference, and
effective policy version here only after approval:

| Decision field | Value |
|---|---|
| Policy owner | `[PENDING POLICY OWNER APPROVAL]` |
| Decision date / version | `[PENDING POLICY OWNER APPROVAL]` |
| Campaign revocation scope | `[PENDING POLICY OWNER APPROVAL]` |
| First Auto Reply after revocation | `[PENDING POLICY OWNER APPROVAL]` |
| Global STOP and later consent | `[PENDING POLICY OWNER APPROVAL]` |
| Manual message effect | `[PENDING POLICY OWNER APPROVAL]` |
| Evidence reference | `[PENDING POLICY OWNER APPROVAL]` |
