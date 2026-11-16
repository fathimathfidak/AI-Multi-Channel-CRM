# Separate Meta Lead Ads Integration

The CRM's `/meta-leads/webhook` endpoint is reserved for the Meta Developer App
configured for Lead Ads. It does not replace the existing Meta or WhatsApp
webhook routes and does not use their credentials.

## Backend configuration

Set these values in the backend's secret store or private environment file.
Do not put App Secrets or Page Access Tokens in frontend configuration, source
control, or logs.

- `META_LEADS_APP_ID`: SIR's Meta App ID.
- `META_LEADS_APP_SECRET`: SIR's Meta App Secret, used to authenticate
  webhook POST signatures.
- `META_LEADS_PAGE_ACCESS_TOKEN`: Page token authorized by SIR's App and
  permitted to retrieve leads from the configured Page.
- `META_LEADS_PAGE_ID`: the Facebook Page ID whose lead events this endpoint
  accepts.
- `META_LEADS_WEBHOOK_VERIFY_TOKEN`: a new random value used for the webhook
  GET verification challenge. It is not the App Secret.
- `META_LEADS_GRAPH_API_VERSION`: Graph API version, default `v25.0`.

The `META_LEADS_*` values are independent from `META_APP_*`, `META_PAGE_ACCESS_TOKEN`,
and the existing Facebook, Instagram, and WhatsApp settings. The webhook uses
the CRM's configured database engine and existing `Meta Ads` market source.

## Meta App and Page setup

1. Create the new App under SIR's Meta Developer account and configure the
   Lead Ads use case.
2. Register the public HTTPS callback URL ending in
   `/meta-leads/webhook` and configure the matching
   `META_LEADS_WEBHOOK_VERIFY_TOKEN`.
3. Configure the Page webhook subscription for the `leadgen` field. Subscribe
   the App to SIR's Facebook Page; a webhook subscription at the App level
   alone does not grant Page lead access.
4. Authorize the App with a person who has the required access to the
   Facebook Page and ad account. Grant the Page lead access through Leads
   Access Manager if access is restricted.
5. Request only permissions required by the Graph API calls being used.
   Meta's Lead Ads retrieval documentation lists `leads_retrieval`,
   `pages_show_list`, `pages_read_engagement`, and `pages_manage_ads` for
   retrieving lead data; webhook setup also requires `pages_manage_metadata`.
   Ad-level details such as campaign information may require additional
   ad permissions, including `ads_management`.
6. Put the resulting SIR Page token and App credentials in backend secrets.
   Do not copy or replace MAM's credentials.

Meta may require App Review, Advanced Access, Business Verification, and
appropriate Page or ad account access before the App can retrieve production
leads. See the [Lead Ads retrieval guide](https://developers.facebook.com/documentation/ads-commerce/marketing-api/guides/lead-ads/retrieving)
and [permissions guidance](https://developers.facebook.com/documentation/development/permissions)
for current requirements.

## Lead processing and duplicates

The endpoint validates GET verification using
`META_LEADS_WEBHOOK_VERIFY_TOKEN` and authenticates POST bodies with
`META_LEADS_APP_SECRET`. It accepts lead events only for
`META_LEADS_PAGE_ID`, fetches the lead with `META_LEADS_PAGE_ACCESS_TOKEN`,
and writes to the existing `public.leads` table using the shared CRM database
engine.

New records use the existing `Meta Ads` source and assignment/notification
flow. The unique `meta_leadgen_id` prevents the same Meta submission from
being inserted twice. A different submission with a phone number that matches
an existing or unresolved CRM identity is also skipped using the existing
phone identity rules. Skipped duplicates are not merged into existing leads.

## Test before advertising

1. Configure the App, callback, Page subscription, permissions, and backend
   secrets in a non-production environment.
2. Confirm Meta's webhook verification succeeds for
   `/meta-leads/webhook`.
3. Use Meta's Lead Ads testing tools to create a test lead for SIR's form.
4. Confirm the test lead appears in the CRM with the expected contact details
   and `Meta Ads` source, and that assignment and salesperson notification
   occur once.
5. Replay the same lead event and confirm no second record or assignment is
   created. Also test a lead whose phone matches an existing CRM lead.
6. Test an invalid signature, an unconfigured Page, and temporary Graph API
   and database failures. Confirm errors do not reveal credentials.
7. Run the existing WhatsApp, Facebook, Instagram, and CRM regression tests
   before enabling the App for live use.

Test leads may be restricted to App roles or test assets while the App is in
development mode. Verify the App's access level and review status before
expecting production leads.
