# WhatsApp campaign consent approval packet

**Status: PENDING APPROVAL — NOT CUSTOMER-READY, NOT LEGAL APPROVAL, AND NOT
AUTHORIZATION TO ACTIVATE AUTOMATION.**

This packet is a decision aid. It does not assert business identity, contact
details, lawful basis, regulatory compliance, Meta approval, or an approved
retention period. Do not copy the unresolved fields to a live consent campaign.

## 1. Business identity and contact fields

The campaign owner must supply and verify every field below before approval:

| Field | Required value | Evidence / approver | Status |
|---|---|---|---|
| Legal entity name | `[PENDING: verified registered entity]` | `[PENDING: authoritative business record]` | PENDING APPROVAL |
| Customer-facing business display name | `[PENDING: exact name]` | `[PENDING: business owner]` | PENDING APPROVAL |
| Place of business / jurisdiction | `[PENDING: approved disclosure, if required]` | `[PENDING: legal review]` | PENDING APPROVAL |
| WhatsApp sender identity and number | `[PENDING: production WABA and number]` | `[PENDING: Meta Business administrator]` | PENDING APPROVAL |
| Customer support contact | `[PENDING: monitored email, phone, or web address]` | `[PENDING: support owner]` | PENDING APPROVAL |
| Privacy notice | `[PENDING: approved URL and version]` | `[PENDING: privacy/legal owner]` | PENDING APPROVAL |
| Campaign owner and escalation contact | `[PENDING: named role and contact route]` | `[PENDING: business owner]` | PENDING APPROVAL |

CRM identity-review evidence records an internal evidence reference. It is not
independent verification of the business identity or legal authority.

## 2. Campaign-specific disclosure inputs

No values may be inferred from this document or from the existing sample
campaign in tests.

| Disclosure | Required approved content | Status |
|---|---|---|
| One specific purpose | `[PENDING: a concrete purpose; not a broad or unrelated marketing purpose]` | PENDING APPROVAL |
| Message categories | `[PENDING: e.g. requested service follow-up; enumerate actual categories]` | PENDING APPROVAL |
| Frequency cap | `[PENDING: maximum messages in a stated period]` | PENDING APPROVAL |
| Duration / end condition | `[PENDING: end date or defined completion/withdrawal event]` | PENDING APPROVAL |
| Audience / eligibility | `[PENDING: who is eligible and any exclusions]` | PENDING APPROVAL |
| Withdrawal channels | `[PENDING: STOP and any supported contact path]` | PENDING APPROVAL |
| Consent wording version | `[PENDING: immutable approved version identifier]` | PENDING APPROVAL |

The application currently schedules at most two campaign follow-ups per
sequence, at the configured fixed intervals of five and ten minutes, and may
send an existing First Auto Reply under its separate feature flag. Those
technical limits are not a business-approved frequency disclosure. The
campaign owner must decide whether those messages are within the disclosed
purpose, categories, frequency, and duration.

## 3. Exact wording proposal — fill, review, then freeze

**DRAFT TEMPLATE ONLY. Replace every bracketed field, obtain approval, and
store the exact final text and its version/hash before presenting it to any
customer. This is not approved wording.**

> **[VERIFIED CUSTOMER-FACING BUSINESS NAME]** would like to send you WhatsApp
> messages for **[ONE SPECIFIC CAMPAIGN PURPOSE]**. Messages may include
> **[EXACT MESSAGE CATEGORIES]**, with no more than **[MAXIMUM NUMBER]**
> messages per **[TIME PERIOD]**, until **[END DATE OR CLEAR END CONDITION]**.
> Reply **STOP** at any time to stop WhatsApp messages from this business.
> You may also withdraw or ask a question by contacting **[MONITORED SUPPORT
> CONTACT]**. For more information about how your information is handled, see
> **[APPROVED PRIVACY NOTICE URL]**. Select “I agree” only if you want to
> receive these messages.

The CRM separately requests phone confirmation, shows the configured
business, purpose, message types, frequency, withdrawal instructions, and
wording, requires an unchecked affirmative checkbox for acceptance, and
provides a decline action. Verify that the exact production form and version
match the approved disclosure.

## 4. Consent evidence collection and protection

Before customer collection, the privacy/security owner must approve the data
inventory and controls. The current workflow records campaign-specific
disclosures and wording version/hash, a single-use token digest, canonical
phone binding, decision/source/timestamp, and campaign-specific staff evidence.
Staff-entered evidence does not itself grant campaign permission. A CRM
evidence reference is an audit locator, not proof that the underlying
document is authentic.

Required controls to approve and verify:

- Collect only evidence needed for the documented campaign purpose.
- Do not put raw consent tokens in logs or permanent message history.
- Restrict consent/evidence table access to specifically authorized roles;
  review role memberships and catalog ACLs.
- Encrypt database connections, backups, and storage under the approved
  security standard; protect keys separately.
- Record administrative evidence reads, changes/reconciliation, and exports
  in an approved audit system.
- Separate immutable consent/revocation source evidence from derived
  eligibility decisions.
- Reconcile access quarterly or at the organization's approved cadence.
- Verify backup expiry follows the approved retention and legal-hold policy.
- Test deletion/anonymization and suppression behavior using synthetic data.

## 5. Proposed retention period — PENDING PRIVACY / LEGAL APPROVAL

**Proposal for owner review only:** retain campaign consent, decline, and
staff-revocation evidence for **24 months after the later of campaign closure
or the customer's last campaign interaction**, then delete or irreversibly
anonymize it unless a documented legal hold or another owner-approved
obligation applies. Retain the minimum suppression evidence necessary to honor
an active withdrawal only for the separately approved period and purpose.

Rationale for discussion: a bounded period may preserve evidence for
operational complaint handling and audit after a campaign ends while avoiding
indefinite retention. The duration is not derived from a verified legal
requirement, and this proposal is not legal advice. Qualified counsel and the
privacy owner must determine applicable jurisdictions, limitation periods,
consumer/privacy rights, recordkeeping obligations, deletion duties, legal
holds, and whether a shorter or longer period is required. They must also
decide how long a minimal STOP/suppression record must persist to prevent
recontact without retaining unnecessary message content.

**Implementation gap:** the current schema records evidence but no general
retention schedule, expiry field, deletion/anonymization job, or backup
purge/rewrite mechanism is established by the reviewed WhatsApp migrations.
Do not promise a 24-month period to customers until policy is approved and
enforced end-to-end, including backups and replicas.

## 6. Required approvals

Every item must have a named authorized approver, decision date, and durable
internal evidence reference. Do not substitute an administrator's arbitrary
reference for the approval itself.

| Owner | Approval required | Status |
|---|---|---|
| Business identity owner | Legal entity, display identity, sender number, authority to message, support contact | PENDING APPROVAL |
| Campaign owner | Purpose, audience, categories, frequency, duration, STOP/withdrawal handling | PENDING APPROVAL |
| Legal / policy owner | Exact wording, applicable jurisdictions, consent mechanism, withdrawal semantics | PENDING APPROVAL |
| Privacy / records owner | Data inventory, proposed 24-month period or replacement, deletion, suppression and backup handling | PENDING APPROVAL |
| Messaging / Meta administrator | WABA/phone, each approved template and locale, component structure, parameter mappings, evidence | PENDING APPROVAL |
| Security / DBA | Roles, least-privilege grants, secrets, audit, backup and restore plan | PENDING APPROVAL |
| Operations / change owner | Alerts, incident response, staged rollout and activation authorization | PENDING APPROVAL |
| Authorized policy owner | Staff revocation scope and First Auto Reply cross-campaign behavior | PENDING POLICY OWNER APPROVAL |

No checkbox in this packet is pre-approved. Preserve the system's disabled
automation flags until approvals and technical prerequisites are documented.
