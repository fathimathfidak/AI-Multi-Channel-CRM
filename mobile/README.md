# AI Multi-Channel CRM mobile client

Flutter application for Android, iOS, and web. It uses the existing FastAPI
REST API, JWT authentication, and PostgreSQL-backed CRM; it does not add a
mobile backend or connect directly to the database.

## Run locally

From this directory:

```powershell
flutter pub get
flutter run
```

By default, Android emulators use `http://10.0.2.2:8001`; iOS simulators and
desktop/web use `http://127.0.0.1:8001`. To run in Chrome, use:

```powershell
flutter run -d chrome --dart-define=API_BASE_URL=http://127.0.0.1:8001
```

Start the existing FastAPI service on port 8001, or override the API base URL
at build/run time:

```powershell
flutter run --dart-define=API_BASE_URL=https://crm-api.example.com
```

Use HTTPS in deployed environments. The native HTTP exceptions are limited to
local development hosts. Browser token persistence uses the web implementation
of `flutter_secure_storage` and requires browser storage and Web Crypto support;
localhost and HTTPS origins provide the required secure context.

## Implemented mobile workflows

- JWT sign-in, secure token persistence, current-user refresh, and role-based
  navigation for Admin, Business Manager, and Sales Person.
- Role-scoped dashboards, lead capture/list/detail/edit, assignment and
  follow-up scheduling, manager team leads, task assignment/completion, and
  AI-scoring inputs.
- Admin sales list/create/edit, pipeline/options, and sales/invoice records.
- Admin product list/create/edit/delete, image upload, active category
  selection, and Facebook/Instagram product publishing actions.
- Admin staff management and manager-to-sales-person assignments.
- Sales Person email status/history/send, notifications, and WhatsApp
  conversations, eligible consent campaigns, template/text messaging, and
  consent-link creation.
- Admin consent campaign draft/listing and evidence-backed review/approval
  screens. Campaign listing is exposed through an Admin-authenticated API route.
- Admin social post registry, Facebook/Instagram account status and webhook
  subscription actions, Google review display/sync, profile, and monthly
  company report views.

These are client implementations against the existing API contracts; they
have not all been exercised against a live CRM database or third-party
provider in this environment.

## Known parity gaps and integration dependencies

- Product categories are selectable but the backend does not expose category
  create/edit/delete APIs. The sales API has no sale-delete endpoint.
- Automatic Facebook/Instagram comment replies remain backend webhook behavior;
  the mobile app does not configure reply rules. Provider account credentials,
  permissions, and webhook subscriptions are required.
- Meta OAuth callbacks return to the web frontend; a dedicated mobile
  deep-link/callback flow is not implemented.
- Google OAuth also returns to the web frontend, so account connection is not
  completed inside the mobile app. The mobile review/sync routes require an
  Admin JWT and use the signed-in Admin's account. The separate legacy
  user-ID-based web review routes remain unauthenticated and must not be used
  as an authorization boundary.
- WhatsApp delivery, email delivery, Google review sync, and social publishing
  require valid provider configuration and permissions. Consent requests
  generate a customer-facing manual link; they do not send it automatically.
- AI scoring is experimental and must not be interpreted as a validated
  prediction.
- Notifications are currently exposed by the backend only for Sales Persons.

Feature parity with the web CRM is therefore not complete. The web frontend is
unchanged.

## Build and checks

```powershell
flutter analyze
flutter test
flutter build web --dart-define=API_BASE_URL=https://crm-api.example.com
flutter build apk --debug --dart-define=API_BASE_URL=https://crm-api.example.com
flutter build ios --dart-define=API_BASE_URL=https://crm-api.example.com
```

Android builds require a JDK and Android SDK. iOS builds require macOS and
Xcode. The current Windows environment has Flutter installed, but no Java/JDK
was available for Android packaging; iOS packaging cannot run on Windows.
