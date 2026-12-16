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
- Android recording access diagnostics: user-authorized Storage Access
  Framework folder scanning, audio metadata inspection, and new-file detection.
  Recordings are read only from the user's selected folder; the app does not
  record calls or access call logs.
- Android lead call sessions: Sales Persons can open the system dialer for a
  lead from Follow-ups and manually place the SIM call. Call session history is
  stored locally using secure storage; device call-state callbacks are
  best-effort and do not access call audio or call history.
- Local recording association: while the app is open, the CRM scans only the
  recording folder explicitly selected in Recording Access Test, retries
  briefly for files still being written, and attempts to match stable
  recordings using timestamp, explicit filename phone number, readability,
  duration, and call-state evidence. Android's device-level call-state
  callbacks cannot confirm call direction, so recordings with that uncertainty
  remain pending salesperson confirmation in Lead Follow-ups. Confirmed
  recordings with a selected local call session are copied to a temporary
  app-private cache, uploaded over the authenticated API, and removed from that
  cache after transfer. The phone's original recording is not modified or
  deleted.
- Call recordings are stored outside public static directories on the backend
  and are accessible only through authenticated, lead-authorized APIs.
  Follow-ups lists uploaded recordings, streams playback with the signed-in
  user's credentials, and downloads through Android's save-file picker.
  Upload status is persisted locally and failed uploads retry with backoff.

Call recording uploads require the `20261214_47_call_recordings` database
migration and the backend's private `CALL_RECORDINGS_STORAGE_DIR` (defaults to
`backend_data/call_recordings`). The upload size limit defaults to 100 MiB and
is configured by `CALL_RECORDINGS_MAX_SIZE_BYTES`. These integrations have
not been tested on a physical Android phone in this environment. The Android
default API address (`10.0.2.2`) is emulator-only; physical-device testing
requires an API address reachable by that device. Use HTTPS for a network
endpoint, or a local development tunnel such as `adb reverse` with the
loopback address.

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
- Native dialer recordings are discoverable only when the device exposes them
  inside a folder the user can select through Android's Storage Access
  Framework. Folder layouts and metadata vary by manufacturer and dialer;
  background scans do not run continuously while the app is closed, and
  timestamp/filename evidence cannot prove that an audio file is a call
  recording. Uncertain matches require manual confirmation and selecting a
  call session before upload. A lead-only confirmation remains local because
  the server requires a session-to-lead association.
- Native call-state tracking asks for Android's `READ_PHONE_STATE` permission
  when the user starts a lead call. Denying it does not prevent opening the
  dialer, but the session may remain unknown. Android exposes coarse,
  device-level ringing/off-hook/idle state; it does not reliably identify call
  direction, the selected SIM, or whether off-hook means the remote party
  answered. Incoming calls may therefore be indistinguishable from the lead
  call, and app/process interruption can leave the session unknown rather than
  ended. The CRM uses `ACTION_DIAL`, so the salesperson must place the call
  manually.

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
Xcode; iOS packaging cannot run on Windows.
