# Instagram Integration Setup

This phase supports connecting an Instagram Professional account, retrieving its media, and replying to comments on mapped posts.

## Meta Developer App

1. Create or select a Meta Developer app with the Instagram product and Business Login for Instagram configured.
2. In the Instagram Business Login settings, register the exact OAuth redirect URI configured by `INSTAGRAM_REDIRECT_URI`. For local development, use the reachable backend callback URL; production must use the deployed HTTPS callback URL.
3. Configure an Instagram App ID and Instagram App Secret. Supply these only to the backend as `META_APP_ID` and `META_APP_SECRET`.
4. Request `instagram_business_basic` and `instagram_business_manage_comments`. Do not request content publishing, messaging, or other scopes for this feature.
5. Add an Instagram Business or Creator account as a test account and grant the app access. Personal Instagram accounts are not supported.

## Backend Environment

Set these server-side values before starting the backend:

- `META_APP_ID`: Instagram App ID from Meta App Dashboard.
- `META_APP_SECRET`: Instagram App Secret from Meta App Dashboard. Never expose it to the frontend.
- `INSTAGRAM_REDIRECT_URI`: exact registered callback URL ending in `/integrations/instagram/callback`.
- `META_GRAPH_API_VERSION`: Graph API version, default `v25.0`.
- `INSTAGRAM_TOKEN_ENCRYPTION_KEY`: Fernet key used to encrypt stored account tokens.
- `FRONTEND_BASE_URL`: CRM frontend origin used for the post-OAuth redirect, default `http://localhost:3000`.

Generate an encryption key in a trusted environment and transfer it to the backend secret store; do not commit it:

```powershell
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Keep the key stable and backed up securely. Changing it without re-encrypting stored tokens makes existing tokens unreadable. Do not log the key or access tokens.

## Database And Migration

Apply the repository Alembic migrations through revision `20261003_13_add_instagram_connections` using the normal deployment migration procedure. Do not apply this migration from the application process.

## Admin Connection

After deployment and migration, sign into the CRM as an Admin, open **Settings → Integrations**, and choose **Connect Instagram**. Sign in with an Instagram Business or Creator account and approve the requested account/media and comment-management permissions. Existing connections must be reauthorized to grant the added comment-management permission. The CRM will show safe account metadata and retrieve the account's media. Tokens are never displayed in the UI.

For dealer accounts not owned or managed by the app operator, Meta may require Advanced Access, App Review, and Business Verification before production use. Confirm current Meta requirements in the Developer Dashboard before release.
