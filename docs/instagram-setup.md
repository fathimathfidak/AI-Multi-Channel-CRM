# Instagram Integration Setup

This phase supports connecting an Instagram Professional account, retrieving its media, and processing comments—including comments that mention the connected business account—on mapped posts.

## Meta Developer App

1. Create or select a Meta Developer app with the Instagram product and Business Login for Instagram configured.
2. In the Instagram Business Login settings, register the exact OAuth redirect URI configured by `INSTAGRAM_REDIRECT_URI`. For local development, use the reachable backend callback URL; production must use the deployed HTTPS callback URL.
3. Configure the Instagram App ID and Instagram App Secret shown in the Instagram Business Login settings. Supply them only to the backend as `INSTAGRAM_APP_ID` and `INSTAGRAM_APP_SECRET`; do not use the parent Meta App credentials from `META_APP_ID` and `META_APP_SECRET`.
4. Request `instagram_business_basic`, `instagram_business_manage_comments`, and `instagram_business_content_publish`. The CRM reads account media, manages comments, and publishes product media. It does not currently use Instagram messaging.
5. Add an Instagram Business or Creator account as a test account and grant the app access. Personal Instagram accounts are not supported.

## Backend Environment

Set these server-side values before starting the backend:

- `INSTAGRAM_APP_ID`: Instagram-specific App ID from the Instagram Business Login settings.
- `INSTAGRAM_APP_SECRET`: Instagram App Secret from those settings. Never expose it to the frontend or logs.
- `INSTAGRAM_REDIRECT_URI`: exact registered callback URL ending in `/integrations/instagram/callback`.
- `META_GRAPH_API_VERSION`: Graph API version, default `v25.0`.
- `INSTAGRAM_TOKEN_ENCRYPTION_KEY`: Fernet key used to encrypt stored account tokens.
- `FRONTEND_BASE_URL`: CRM frontend origin used for the post-OAuth redirect, default `http://localhost:3000`.

Instagram webhook POST notifications must include Meta's
`X-Hub-Signature-256` header. The backend validates its SHA-256 HMAC against
the exact raw request body using `INSTAGRAM_APP_SECRET`, the secret belonging
to the Instagram Business Login app configured by `INSTAGRAM_APP_ID`.
Requests fail closed if the signature is missing or invalid.
`META_WEBHOOK_VERIFY_TOKEN` remains the separate value used only for the GET
subscription verification challenge. The backend processes `comments`
notifications; messaging and other webhook fields are ignored. Business
account mentions are detected from the comment text in that supported
notification payload; there is no separate `mentions` webhook subscription
for Instagram Login.

In the Meta App Dashboard, configure the Instagram webhook callback as
`https://<backend-host>/instagram/webhook`, enter the same verification token,
and subscribe the app to the `comments` field only. Then, for each connected
account, an Admin must explicitly select **Subscribe comment events** on
**Settings → Integrations → Instagram**. This per-account action calls
`/{instagram-account-id}/subscribed_apps` with `subscribed_fields=comments`;
both the Dashboard field subscription and the account subscription are needed
for delivery.

For regular comments, the CRM replies through
`/{top-level-comment-id}/replies`. Business-mention comments are routed through
`/{instagram-account-id}/mentions`, using the comment and media IDs supplied in
the `comments` notification. Duplicate notifications are suppressed by comment
ID. Follow-up replies load prior customer comments from the thread and target
the top-level comment, as required by Meta's reply endpoint. A customer handle
is included as plain `@username` text when Meta provides a valid username.
Meta's documented comment reply API does not provide structured mention
markup, so the CRM cannot guarantee this text becomes a clickable mention.

These endpoints, the `comments` payload, and the `instagram_business_basic`
and `instagram_business_manage_comments` permissions are documented for
Instagram Login in Meta's
[comment moderation guide](https://developers.facebook.com/documentation/instagram-platform/comment-moderation/)
and [Instagram Login mentions guide](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-instagram-login/mentions/).

Generate an encryption key in a trusted environment and transfer it to the backend secret store; do not commit it:

```powershell
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Keep the key stable and backed up securely. Changing it without re-encrypting stored tokens makes existing tokens unreadable. Do not log the key or access tokens.

## Database And Migration

Apply the repository Alembic migrations through revision `20261026_15_create_instagram_processed_comments` using the normal deployment migration procedure. This forward-only migration creates or reconciles `public.instagram_processed_comments` to use `comment_id TEXT PRIMARY KEY`, `status`, `created_at`, and `updated_at`, with statuses `processing`, `replied`, `failed`, `skipped`, and `unknown`. It preserves existing rows and changes legacy `sent` statuses to `replied` because the previous webhook wrote `sent` only after Meta's response passed its success check. Unexpected status values stop the migration for manual review. Do not apply migrations from the application process.

The webhook publishes replies with
`POST https://graph.instagram.com/v{version}/{ig-comment-id}/replies`. It
marks the original comment `replied` only when Meta returns a reply ID.
Definite provider errors are `failed`; timeouts, server errors, malformed
success responses, or missing reply IDs are `unknown`. Unknown outcomes are
not retried automatically because Meta may already have accepted the first
request. Duplicate webhook deliveries are suppressed by the unique comment ID.

## Admin Connection

After deployment and migration, sign into the CRM as an Admin, open **Settings → Integrations**, and choose **Connect Instagram**. Sign in with an Instagram Business or Creator account and approve the requested account/media and comment-management permissions. Existing connections must be reauthorized to grant the added comment-management permission. Map each published post to its CRM Product, then select **Subscribe comment events** for the relevant account. The CRM will show safe account metadata and retrieve the account's media. Tokens are never displayed in the UI.

For dealer accounts not owned or managed by the app operator, Meta may require Advanced Access, App Review, and Business Verification before production use. Confirm current Meta requirements in the Developer Dashboard before release.
