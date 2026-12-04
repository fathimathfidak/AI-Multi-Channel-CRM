# Facebook Page Comment Replies

The integration receives Page feed comment events and posts public, AI-generated
replies for CRM-mapped Facebook posts. It does not send private replies.

## Meta App Setup

1. Configure Facebook Login for Business and request
   `pages_manage_engagement`, `pages_read_engagement`, and
   `pages_read_user_engagement` for Page comment replies. Request
   `pages_manage_posts` for the CRM's Page publishing feature, plus
   `pages_manage_metadata` and `pages_show_list` for Page feed webhooks.
   The documented reply method also requires the Page Mentioning feature.
   Meta may require Advanced Access, App Review, and Business Verification
   for production.
2. Ensure the authorizing person has the `MODERATE` and `CREATE_CONTENT`
   Page tasks for comment replies. Page feed subscription requires one of
   `CREATE_CONTENT`, `MANAGE`, or `MODERATE`.
3. In the Meta App Dashboard, configure the Page webhook callback as
   `https://<backend-host>/facebook/webhook`, use the configured
   `META_WEBHOOK_VERIFY_TOKEN`, and subscribe the app to the Page `feed` field.
   The Page subscription alone does not replace the app-level field
   subscription.
4. Configure `FACEBOOK_APP_ID`, `FACEBOOK_APP_SECRET`,
   `FACEBOOK_CONFIG_ID`, `FACEBOOK_REDIRECT_URI`,
   `FACEBOOK_TOKEN_ENCRYPTION_KEY`, and `META_GRAPH_API_VERSION` only in the
   backend secret store. The webhook signature uses the app secret; the
   verification token is a separate value. Never log or expose credentials.

Meta's Page `subscribed_apps` reference documents `POST
/{page-id}/subscribed_apps` with `subscribed_fields` and requires
`pages_manage_metadata`, `pages_show_list`, and an eligible Page task:
[Page Subscribed Apps](https://developers.facebook.com/docs/graph-api/reference/page/subscribed_apps/).
Meta's Page Webhooks guide likewise requires the Page `feed` field at both
the app and Page subscription levels:
[Webhooks for Pages](https://developers.facebook.com/docs/graph-api/webhooks/getting-started/webhooks-for-pages).

## CRM Setup

Connect the Facebook account as an Admin under **Settings → Integrations →
Facebook**. Each connected Page is listed separately. Select **Subscribe feed
events** for each Page that should deliver comments; the backend uses that
Page's own encrypted Page access token and sends
`subscribed_fields=feed` to `/{page-id}/subscribed_apps`. The action only
operates on a Page connected by the current Admin and reports whether Meta
confirmed the subscription.

Map each CRM-published Facebook post to its CRM Product. For a verified,
signed Page feed event, the webhook matches the event Page to its connected
Page token and the external post ID to an active CRM Product mapping. The
existing Ollama-backed product reply generator receives the product name,
price, and comment text.

Meta's Pages API **Comments and @mentions** guide documents replying to a
comment by posting to the comment's `comments` edge with the message and a
mention token for the comment author's Page-scoped ID (PSID). The CRM sends:

```text
POST https://graph.facebook.com/v{version}/{comment-id}/comments
message=<generated reply> @[<comment-author-PSID>]
access_token=<that Page's access token>
```

The `@[PSID]` token is required by the documented Pages API reply semantics;
the author ID comes from the signed Page feed event. Comments without a
usable numeric author ID are skipped rather than risking a malformed request.
The generated AI text is kept intact before the mention token. Posting to
`/{comment-id}/comments` creates a reply; posting to `/{comment-id}` updates
the existing comment and must not be used. The code does not send the
customer's original text and does not use a private-reply endpoint. A returned
new reply ID is required before the original comment is marked `replied`.

Sources: [Pages API Comments and @mentions](https://developers.facebook.com/documentation/pages-api/comments-mentions),
[Comment node reference](https://developers.facebook.com/docs/graph-api/reference/comment/).

The OAuth Page lookup requests the Page `tasks` field, but the callback does
not persist or locally validate each Page's task list. The authorizing person
must have the documented `MODERATE` task (and any other task required by the
enabled Page features); Meta enforces these task and permission grants when
the operation is attempted. The Meta Login for Business configuration must
grant the permissions listed above. A connected Page record alone does not
prove that those grants are present.

## Statuses, Retries, And Migration

Comments move through `processing`, then one of `replied`, `failed`,
`skipped`, or `unknown`. A confirmed reply is `replied`; a self-authored event
or an unmapped/ineligible comment is `skipped`. Explicit provider rejection
or AI failure is `failed`. A timeout, server-side error, or response without
a reply ID is `unknown` because Meta may have accepted the reply. Ambiguous
outcomes are not automatically retried; duplicate comment IDs are suppressed.
Connection timeouts and qualifying rate-limit rejections may be retried once
because those responses indicate the reply was not accepted.

The forward-only migration file
`20261201_45_facebook_comment_statuses.py` (revision
`20261201_45_fb_comment_status`) maps legacy `sent` rows to `replied`
and `self` rows to `skipped`, then constrains statuses to the five states
above. Review and apply this migration through the normal deployment
migration process before enabling this code against an existing database.
Do not run it from the application process.
