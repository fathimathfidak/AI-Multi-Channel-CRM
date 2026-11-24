# Meta Lead CRM Foundation

This project contains a minimal CRM foundation with an independent Next.js frontend and FastAPI backend. The existing Meta Lead Ads read and webhook functionality remains available, and the backend connects to the existing `meta_lead_test_db` PostgreSQL database.

No CRM tables, users, user types, or admin modules are created yet. The existing `meta_leads` table is not modified.

## Project structure

```text
backend/                 FastAPI app, SQLAlchemy engine, Alembic setup
frontend/                Next.js + React + TypeScript app
test_meta_lead.py        Existing Meta API and webhook implementation
test_webhook.py          Existing webhook test
test_auth.py             Authentication tests
requirements.txt         Python dependencies
.env.example             Environment variable template
```

## 1. Create a virtual environment

Open PowerShell in this folder and run:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If PowerShell blocks activation, use the Python executable directly instead:

```powershell
.\.venv\Scripts\python.exe --version
```

## 2. Install backend requirements

With the virtual environment active, run:

```powershell
python -m pip install -r requirements.txt
```

Install the frontend dependencies separately:

```powershell
Set-Location frontend
npm install
```

## 3. Create your environment file

Copy the example file:

```powershell
Copy-Item .env.example .env
```

Open `.env` and set:

- `META_PAGE_ACCESS_TOKEN`: put your Meta Page Access Token after the equals sign.
- `META_LEAD_FORM_ID`: put the ID of the Facebook or Instagram Lead Form after the equals sign.

Keep `.env` private. The script sends the token to Meta but never prints it.

## 4. Run the test

```powershell
python test_meta_lead.py
```

## Successful output

A successful run looks similar to this:

```text
Lead ID: 123456789012345
Created time: 2026-09-03T12:34:56+0000
Form ID: 987654321098765
Field data: full_name = Example Person
Field data: email = person@example.com
Field data: phone_number = +15551234567
```

The exact fields depend on the questions configured in the form. If the request succeeds but the form has no leads, the script reports that no leads were returned.

## Run the backend

From the repository root:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --port 8000
```

The API health check is available at `GET http://localhost:8000/health`.

## Run the frontend

In a second terminal:

```powershell
Set-Location frontend
npm run dev
```

The placeholder page is available at `http://localhost:3000`.

## Browser tests for WhatsApp consent

The frontend consent workflow uses Playwright Test with Chromium. Install the
browser once, then run the browser suite from `frontend`:

```powershell
npx playwright install chromium
npm run test:e2e
```

The suite starts a loopback-only Next.js server, runs desktop and mobile
Chromium projects, and mocks all backend requests with synthetic test data.
It builds the frontend first and uses the local production server (not
`file://` navigation).
The application API URL is forced to loopback and intercepted by the browser
tests. Both WhatsApp automation flags are forced off for the test server; the
backend and background workers are not started.

## Admin authentication

Set a private signing key in `.env` before using authentication. Generate one
without putting it in source control:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Copy the generated value into `JWT_SECRET_KEY` in `.env`. The key is used only
by FastAPI and is never included in frontend code.

Create the first active ADMIN interactively. The password is prompted twice
and stored as an Argon2 hash; it is never written to source code or printed:

```powershell
.\.venv\Scripts\python.exe -m backend.seed_admin `
	--first-name Ada `
	--last-name Admin `
	--email admin@example.com
```

The command refuses to create another ADMIN if one already exists. It writes
to the existing `users` table only and does not create tables or modify
`priority`, `leads`, or `meta_leads`.

The login endpoint is `POST /auth/login` with `email` and `password`. It
returns a short-lived JWT and safe user fields including `user_type_id`.
`GET /admin/me` requires `Authorization: Bearer <token>` and allows only
active ADMIN users. The frontend stores the access token for the browser
session, verifies it through `/admin/me`, and redirects administrators to
`/admin/dashboard`.

## Alembic

Apply Alembic migrations explicitly through the normal deployment procedure:

```powershell
.\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini upgrade head
```

The WhatsApp common automatic reply uses the WhatsApp webhook and Cloud API already used by the CRM. It sends the fixed response once per CRM lead conversation, and needs migration `20261026_16_whatsapp_common_auto_reply` applied before deploying the updated backend. Instagram direct messages and Facebook Messenger are not integrated; Instagram comment replies remain a separate feature.

## WhatsApp Consent and Messaging

The initial fixed-text WhatsApp auto-reply is independently controlled by
`WHATSAPP_INITIAL_AUTO_REPLY_ENABLED` and defaults to `false`. A confirmed
manual salesperson message schedules Follow-up 1 and Follow-up 2 at 24 and 48
hours after provider acceptance. A newer confirmed manual message replaces
the previous schedule. A linked, verified customer reply cancels active stages.

The follow-up worker sends only when explicitly enabled. Production sending
defaults off with `WHATSAPP_FOLLOWUP_OUTBOUND_SENDING_ENABLED=false`; campaign
consent diagnostics and enforcement must also be enabled with
`WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED=true` and a configured
`WHATSAPP_CUSTOMER_FOLLOWUP_CAMPAIGN_ID`. Before each send the worker checks
the verified inbound history, lead identity and assignment, suppression,
global opt-out, and campaign permission. It sends configured text only while
the 24-hour service window is open. Outside that window it requires a currently
Meta-approved template, an exact name/language match, valid configured
parameters, and a template approval reference. Missing or invalid templates
skip that stage; free text is never used as a fallback. Send outcomes that are
uncertain become `unknown` and are not retried automatically.

The `WHATSAPP_FOLLOWUP_TEST_MODE_ENABLED` switch also defaults off. When
enabled, it restricts outbound follow-ups to leads in
`WHATSAPP_FOLLOWUP_TEST_LEAD_IDS` whose E.164 numbers are also in
`WHATSAPP_FOLLOWUP_TEST_PHONE_NUMBERS`. Both allowlists are required. The test
delay is `WHATSAPP_FOLLOWUP_TEST_DELAY_SECONDS` (30–3600 seconds, default 300);
it changes only schedules created for those allowlisted leads while test mode
is enabled. Production schedules remain 24/48 hours. Configure stage text or
template settings in `.env.example` before a controlled test; test mode does
not bypass assignment, opt-out, or campaign-consent checks.

“Not Interested” replies are recorded as persistent follow-up suppressions.
Only explicit later re-engagement phrases clear that suppression
automatically. An active CRM Admin can also reset it with
`POST /admin/whatsapp/leads/{lead_id}/follow-up-suppression/reset`; resets are
audited. Apply migration `20261116_36` before deploying this behavior.

Run the database-backed worker with `python -m backend.whatsapp_followups`.
It polls every 30 seconds. The worker does not send anything unless one of the
explicit outbound or test-mode switches is enabled.

For an assigned lead, the first eligible inbound WhatsApp message can trigger
the existing fixed-text initial auto-reply once. The initial auto-reply is
separate from manual messages and is unaffected by removal of no-response
follow-ups.

When a verified clear WhatsApp opt-out request is received, the webhook
records the opt-out and does not claim or send an initial automatic reply for
that message. A global opt-out is checked again immediately before an initial
reply is sent and continues to block campaigns for the matching lead and
canonical phone number.

If Meta confirms an initial reply but the CRM cannot persist the normal reply,
it makes a separate best-effort write of the provider message ID and
acceptance timestamp while marking the claim `unknown`. It never retries the
send. This leaves an operator-reconciliation case: the CRM has provider
acceptance evidence when the fallback write succeeds, but the normal CRM
message may be missing.
If the database also rejects that fallback write, the claim may remain
`processing`; inspect and reconcile it manually before any further action.

Revisions `20261027_18` through `20261107_31` remain in migration history;
this change does not alter or run them. Revision `20261028_19` also adds
verified inbound provenance and all-campaign STOP records. Revision
`20261029_20` records the Meta provider ID and acceptance timestamp for the
initial reply. Revision `20261030_21` records which salesperson claimed the
initial reply and whether an outbound request was started. Revision
`20261031_22` adds a shared deterministic opt-out classifier used by the
webhook. Revision `20261031_23` adds campaign message disclosures,
business-identity review evidence, staff-initiated one-time consent links, and
customer acceptance/decline records. Revision `20261101_24` enforces assigned
salesperson or administrator authorization in the database, binds each request
to the lead's canonical phone, and records the initiating staff user. These
migration files have been prepared but are not automatically applied by the
application.

The consent workflow lets an administrator or the assigned salesperson
generate a campaign-specific link from the CRM Leads or Messages screen. Staff
must copy and send the link manually; generation never sends a WhatsApp
message. The random token is placed in the URL fragment, exchanged for a
SHA-256 digest on the backend, expires after 24 hours, and is single-use.
Outbound message history redacts the token while the manual WhatsApp send uses
the original link.

The customer form shows the configured business display name, campaign
purpose, message types, frequency, withdrawal instructions, and exact
versioned consent wording. The checkbox starts unchecked; the customer can
also explicitly decline. The customer confirms the phone number against the
canonical number stored with the consent request. A successful acceptance
records a customer-form consent event and decision timestamp; staff-entered
evidence alone does not grant automated campaign permission. A verified global
STOP continues to block campaigns until a later explicit campaign-specific
customer grant, which does not renew unrelated campaigns.

Revision `20261102_26` adds a nullable canonical WhatsApp identity while
preserving unresolved legacy values. Revision `20261102_27` adds the
forward-only compatibility path: active administrators can review a lead's
unchanged phone snapshot using an internal evidence reference, and must supply
a verified region for national-format values. Explicit international values
are validated with the existing phone-number library. Invalid values,
unverified numbers, and duplicate or ambiguous identities remain unresolved;
the workflow never merges leads. Review and message-reconciliation actions
are auditable, and do not send messages.

Revision `20261106_28` adds durable manual-send attempt outcomes, provider
message IDs, CRM-history reconciliation evidence, and an unresolved-attempt
index. Revision `20261106_29` uses a PostgreSQL-compatible evidence-reference
constraint while preserving the 512-character limit. Revisions `20261107_30`
and `20261107_31` provide follow-up template audit fields; the local scheduler
uses the follow-up sequence and stage tables, but does not send messages.

An administrator may reconcile a previously claimed inbound event only when
its verified sender exactly matches the lead's canonical identity. The
original message body is not retained for unlinked events, so the conversation
history receives an explicit content-unavailable notice rather than invented
or reconstructed customer text. A reconciled verified STOP is recorded in the
same transaction. Pre-existing consent requests keep their original phone
binding; acceptance is refused unless the lead's current canonical identity
matches that binding.

The admin API exposes `GET /admin/whatsapp/unlinked-messages`,
`POST /admin/leads/{lead_id}/canonical-phone-review`, and
`POST /admin/whatsapp/unlinked-messages/{message_id}/reconcile`. These actions
require an active administrator and an internal evidence reference. Review
requests include the exact phone snapshot; national-format numbers also
require a verified two-letter region. The message listing returns verified
sender metadata only and never exposes the discarded message body.

Revisions `20261031_23` through `20261107_31` are forward-only and have not
been applied to a persistent database by this implementation. The migrations do
not enable campaign activation; existing activation safeguards remain in
force. Recording a business identity review in the CRM is an internal
evidence reference, not independent verification or legal approval. Do not
collect customer consent or use this workflow for a campaign until business
identity, purpose, wording, frequency, approval authority, and
retention/deletion policy have been formally approved. The required-materials
review reference is a workflow gate, not proof that those approvals exist.
The retention period remains unset.

An initial-reply claim in `processing` with send tracking enabled and no
`send_started_at` is known not to have reached the outbound request in the
tracked code path. A recorded `send_started_at` without provider acceptance
evidence is unresolved: the request may or may not have reached Meta. Older
claims without send tracking are also unresolved. The webhook does not process
Meta message-status updates, and this repository has no provider-message
acceptance lookup; do not infer acceptance from age or retry these claims.

When a claim is `unknown` with a provider message ID, acceptance timestamp,
salesperson, and verified inbound provenance, an operator may explicitly run
the reconciliation command below after verifying the configured database
target. It only links the confirmed accepted message to CRM history, marks
the claim `replied`, and does not create follow-up stages or send anything.
Incomplete or conflicting evidence is left unchanged for investigation.

```powershell
.\.venv\Scripts\python.exe -m backend.whatsapp_reply_reconciliation --lead-id <lead-id> --confirm
```

Inspect the configured `META_TEST_DB_*` database target before running this
command. The command is an operator write operation; `--confirm` is required
and does not verify that the selected database is safe or disposable.

Every manual CRM send is first recorded in
`whatsapp_manual_send_attempts` as `processing`. A valid provider message ID
records `accepted` and message history transactionally; a definite provider
rejection records `failed`; timeouts, HTTP 408/5xx, malformed responses, and
missing IDs become `unknown`. The CRM warns users not to retry an unknown
attempt. A stale `processing` attempt is changed to `unknown`; it is never
resent automatically.
For an unknown manual attempt, an active administrator must first verify the
attempt against authoritative Meta records; the CRM does not query Meta for
reconciliation and must not infer acceptance or rejection from elapsed time.
Submit the verified outcome and evidence reference to
`POST /admin/whatsapp/manual-send-attempts/{attempt_id}/reconcile`. Acceptance
also requires the provider message ID and a timezone-aware acceptance time;
definite failure requires an evidence reference. A confirmed late acceptance
is saved to CRM message history idempotently. If evidence is inconclusive,
leave the attempt unknown and escalate rather than retrying.

Salesperson manual messages also require a latest verified inbound event for
the lead's current canonical phone inside the 24-hour service window. The
endpoint fails closed when there is no verified timestamp or the window has
expired. The application has no verified approved-template configuration or
template-send path, so it does not attempt a template outside the window.

Do not use the consent workflow for campaigns until the customer-facing
consent wording, campaign purpose, approval authority, business/legal
identity, and evidence-retention/deletion policy have been approved. These
approvals are
currently unresolved. Existing leads do not have inferred consent. Consent
APIs remain available, but this application no longer schedules or sends
no-response follow-up messages.

Production deployment is additionally blocked until the `consent_owner` and
`consent_runtime` role ownership, memberships, and grants have been verified
for the target database. Revisions `20261028_19` through `20261107_31` are
forward-only; take and verify an approved backup and rehearse the complete
migration chain on a disposable PostgreSQL instance before scheduling
production migration. Establish monitoring and an operator review procedure
for `processing` and `unknown` initial-reply claims. Verify the Meta webhook
signature configuration and endpoint behavior before enabling the separate
initial automatic reply.

One deterministic database classifier recognizes exact opt-out commands
(`STOP`, `UNSUBSCRIBE`, `CANCEL`, `END`, or `QUIT`) and clear requests such as
“Please stop contacting me” or “Do not message me again.” It avoids ambiguous
conversation such as “Can we cancel the meeting?” A verified global opt-out
continues to block campaign messaging until an explicit campaign-specific
customer grant is recorded. Ordinary messages do not clear an opt-out.

Staff-entered revocation is currently campaign-scoped: its evidence creates a
`staff_revoke` event for a particular campaign, and campaign follow-up
permission requires a later qualifying customer-form grant. First Auto Reply
checks for any unresolved campaign-scoped staff revocation for the same
canonical customer before claiming and again immediately before sending. This
is a temporary conservative suppression across campaign purposes: a valid
later customer-form grant resolves the earlier revocation only for that same
campaign, while another unresolved campaign revocation still suppresses First
Auto Reply. Global STOP remains a separate all-campaign block. A policy owner
must approve whether cross-campaign suppression is the intended First Auto
Reply rule or provide an authorized purpose-to-campaign mapping; until then,
do not narrow this fail-closed behavior.

The proposed customer-facing consent wording and evidence-retention policy
are explicitly pending approval in
[`docs/whatsapp-consent-policy-proposal.md`](./docs/whatsapp-consent-policy-proposal.md).

## Automatic salesperson assignment reminders

The former manual Follow-up pages and APIs are removed. Existing Follow-up
tables, records, notification references, and the legacy
`backend.follow_up_reminders` job are retained; no historical Follow-up data is
deleted. The legacy job remains separate from assignment reminders.

New lead assignments queue two persistent in-app notification stages:

- Call the customer after `ASSIGNMENT_CALL_REMINDER_MINUTES` (default
  `1440`, or 24 hours).
- Email/message the customer after `ASSIGNMENT_MESSAGE_REMINDER_MINUTES`
  (default `2880`, or 48 hours).

Both offsets are measured from the original assignment time. The reminders are
CRM notifications only; they never send customer messages and are not
suppressed when the salesperson has already contacted the customer.
Pending reminders are cancelled when the assignment is no longer active or its
salesperson is inactive. Each new assignment gets its own pair of stages. Set
the two environment variables to override the defaults; values are read when
each lead is assigned. Updating the environment does not change reminder rows
that have already been queued.

### Deployment and existing pending reminders

Migration `20261026_17` creates the persistent queue and notification
idempotency constraint. The local TEST database was read-only checked on
2026-11-11 and reports revision `20261106_28`; the reminder table, notification
column, and indexes are present. Do not infer the applied revision in another
environment from this result. The repository currently has two migrations
using revision ID `20261026_17`, so Alembic history fails. Do not run an
upgrade until the conflicting migration history has been reconciled using
verified revision state from every deployment environment.

#### Confirm the configured target and back it up

The current local application configuration resolves to database
`meta_lead_test_db` on `127.0.0.1:5432`, role `postgres`. That is the configured
target in this checkout; do not assume it is a production database. Confirm the
target in the deployment environment before backing up or changing anything.
This command prints only the database, host, port, and username (never the
password):

```powershell
Set-Location D:\Meta-Lead-Test
@'
from sqlalchemy.engine import make_url
from backend.config import database_url
url = make_url(database_url())
print(f"database={url.database}")
print(f"host={url.host}")
print(f"port={url.port}")
print(f"username={url.username}")
'@ | .\.venv\Scripts\python.exe -
```

To verify the database selected by a live application connection, use this
read-only identity query:

```powershell
@'
from sqlalchemy import create_engine, text
from backend.config import database_url
engine = create_engine(database_url(), pool_pre_ping=True)
try:
    with engine.connect() as connection:
        row = connection.execute(text(
            "SELECT current_database(), inet_server_addr(), "
            "inet_server_port(), current_user"
        )).one()
        print(f"database={row[0]}; host={row[1]}; port={row[2]}; username={row[3]}")
finally:
    engine.dispose()
'@ | .\.venv\Scripts\python.exe -
```

Create a custom-format backup outside the repository, in a timestamped
directory. PostgreSQL's `--password` option prompts securely; never put the
password in the command, a script, or a log. These commands use the current
local target and PostgreSQL 17 tools found at `D:\PostgreSQL\17\bin`:

```powershell
$pgBin = 'D:\PostgreSQL\17\bin'
$backupRoot = 'D:\Meta-Lead-Test-Backups'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$backupDir = Join-Path $backupRoot $stamp
New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
$backupFile = Join-Path $backupDir 'meta_lead_test_db.dump'

& (Join-Path $pgBin 'pg_dump.exe') `
    --format=custom `
    --file="$backupFile" `
    --host=127.0.0.1 `
    --port=5432 `
    --username=postgres `
    --password `
    --dbname=meta_lead_test_db
if ($LASTEXITCODE -ne 0) { throw "pg_dump failed with exit code $LASTEXITCODE" }

$backup = Get-Item -LiteralPath $backupFile
if ($backup.Length -le 0) { throw "Backup is empty: $backupFile" }
Write-Host "Backup file: $($backup.FullName); bytes: $($backup.Length)"

$tocFile = Join-Path $backupDir 'archive-list.txt'
& (Join-Path $pgBin 'pg_restore.exe') --list "$backupFile" *> "$tocFile"
if ($LASTEXITCODE -ne 0) { throw "pg_restore --list failed" }
if ((Get-Item -LiteralPath $tocFile).Length -le 0) {
    throw "Archive listing is empty: $tocFile"
}
Get-Content -LiteralPath $tocFile -TotalCount 20
```

`pg_restore --list` verifies that the custom archive can be read and contains
archive entries; it is not a substitute for a test restore. For restore
verification, create a **new, uniquely named disposable database** and restore
into that database only. Do not use the configured database name as the
restore target. Example commands (not run by this project):

```powershell
$restoreDb = "meta_lead_test_restore_$stamp"
& (Join-Path $pgBin 'createdb.exe') `
    --host=127.0.0.1 `
    --port=5432 `
    --username=postgres `
    --password `
    "$restoreDb"
if ($LASTEXITCODE -ne 0) { throw "Could not create disposable restore database" }

& (Join-Path $pgBin 'pg_restore.exe') `
    --exit-on-error `
    --no-owner `
    --no-privileges `
    --host=127.0.0.1 `
    --port=5432 `
    --username=postgres `
    --password `
    --dbname="$restoreDb" `
    "$backupFile"
if ($LASTEXITCODE -ne 0) { throw "Restore into $restoreDb failed" }
```

Confirm the disposable database name before running the restore. Keep it
separate from production and do not add `--clean` or point `--dbname` at the
source database. The commands above were provided for review only and were not
executed.

Before deployment, back up the database and update the deployed environment
configuration to:

```text
ASSIGNMENT_CALL_REMINDER_MINUTES=1440
ASSIGNMENT_MESSAGE_REMINDER_MINUTES=2880
```

The repository `.env.example` shows these defaults. Updating `.env.example`
does not overwrite an existing private `.env`.

To transition reminders previously queued with shorter delays, first stop or
disable every running reminder worker so it cannot deliver a short-delay row
while the transition is being reviewed. From the repository root, run the
report-only mode:

```powershell
Set-Location D:\Meta-Lead-Test
.\.venv\Scripts\python.exe -m backend.reschedule_assignment_reminders
```

The report contains the sanitized database target and counts only (not lead or
salesperson details). It examines pending `call` and `email_message` rows and
identifies rows eligible for rescheduling from their original
`lead_assignments.assigned_at`. Eligibility
requires a matching, currently assigned lead and salesperson, an active
salesperson account, and no linked notification. Delivered/cancelled reminders,
invalid/reassigned reminders, and reminders with existing notifications are
not changed. No records are created or deleted.

Review the report and database target before explicitly applying the change:

```powershell
.\.venv\Scripts\python.exe -m backend.reschedule_assignment_reminders --apply `
    --confirm-target 'meta_lead_test_db@127.0.0.1:5432/postgres'
```

The apply operation is transactional and repeatable: it updates only eligible
pending rows, and a second run reports already-correct rows without updating
them. Do not run `--apply` until the configured database and dry-run report
have been reviewed. `--apply` refuses to run unless `--confirm-target` exactly
matches the configured `database@host:port/username`; use the value printed by
the dry run and re-check that it is the intended database. This code does not
run the transition at application startup. It does not modify notifications
or historical records.
The one-time transition intentionally uses fixed offsets of 1440 and 2880
minutes; later new assignments use the configurable environment values.

After the transition, deploy/restart the backend and run the worker once
manually before enabling the scheduled task. Existing pending reminders are
handled by the transition; new assignments use the current environment
intervals. If an incorrect interval was applied, stop the worker, correct the
environment, run the report-only command, review it, then apply again.
Already-delivered notifications are preserved and cannot be recalled by this
rescheduler.

Run the one-shot reminder worker manually from the repository root:

```powershell
.\.venv\Scripts\python.exe -m backend.assignment_reminders
```

### Windows Task Scheduler setup and operations

The task-registration script is intentionally not run by application
deployment. Review both scripts before registration:

- `scripts\Register-AssignmentRemindersTask.ps1` refuses to overwrite an
  existing task with the same name and prompts for the task account password.
- `scripts\Run-AssignmentReminders.ps1` starts the one-shot Python worker,
  writes output and exit status to `logs\assignment-reminders.log`, and
  rotates at 5 MB, retaining ten rotated files. Restrict access to this log
  directory to administrators and the task account.

Prefer a dedicated least-privilege Windows account with read/execute access to
the project and `.env`, write access to `logs`, and only the rights needed to
run a scheduled batch task. Confirm its PostgreSQL access separately. Do not
put database passwords in task arguments. The registration prompt is not
logged; Task Scheduler stores the task credential using Windows-protected
credential storage. The account must be allowed to log on as a batch job.

Review then register from an elevated PowerShell session if required by local
policy. The definition includes a one-shot boot trigger plus a daily calendar
trigger that repeats every minute for one day and recurs daily. It starts
missed work as soon as possible, retries failures, and ignores overlapping
instances. The one-day daily repetition makes the recurring calendar visible
to Task Scheduler as well as preserving the boot start:

```powershell
Set-Location D:\Meta-Lead-Test
.\scripts\Register-AssignmentRemindersTask.ps1 -TaskUser 'DOMAIN\svc-crm-reminders'
```

Replace the sample account with the dedicated account you provisioned. The
script does not overwrite an existing task; inspect or rename an existing task
before deciding on a separate reviewed change.

For an existing task, first preview the proposed XML without changing the
registered task:

```powershell
.\scripts\Register-AssignmentRemindersTask.ps1 `
    -TaskUser 'DOMAIN\svc-crm-reminders' `
    -PreviewXml
```

After reviewing the XML and explicitly approving an update, run the same
script with `-UpdateExisting`. It first exports the current definition to a
timestamped XML file outside the repository under
`D:\Meta-Lead-Test-Backups\ScheduledTasks`; it refuses to update if export
fails or the backup is empty. It then prompts for the task account password
and registers the new definition. Do not use `-UpdateExisting` until the
export path and preview have been reviewed:

```powershell
.\scripts\Register-AssignmentRemindersTask.ps1 `
    -TaskUser 'DOMAIN\svc-crm-reminders' `
    -UpdateExisting
```

`IgnoreNew` prevents overlapping task instances. Therefore, if a worker
execution lasts longer than one minute, Task Scheduler will skip that minute's
launch rather than overlap database work; one launch every minute cannot be
guaranteed while also forbidding overlap for a worker that exceeds one minute.
The current task history recorded a skipped launch because an instance was
still running. The 72-hour execution limit is retained so a slow worker is not
forcibly terminated while potentially processing database work.

Inspect the task and recent worker status:

```powershell
Get-ScheduledTask -TaskName 'MetaLeadCRM-AssignmentReminders' |
    Format-List TaskName, State, TaskPath
Get-ScheduledTaskInfo -TaskName 'MetaLeadCRM-AssignmentReminders' |
    Format-List LastRunTime, LastTaskResult, NextRunTime
Get-Content D:\Meta-Lead-Test\logs\assignment-reminders.log -Tail 100
```

Manually run it:

```powershell
Start-ScheduledTask -TaskName 'MetaLeadCRM-AssignmentReminders'
```

Disable without deleting the definition:

```powershell
Disable-ScheduledTask -TaskName 'MetaLeadCRM-AssignmentReminders'
```

Remove only after review:

```powershell
Unregister-ScheduledTask -TaskName 'MetaLeadCRM-AssignmentReminders' -Confirm
```

The database worker uses a transaction, `FOR UPDATE SKIP LOCKED`, assignment
row locks, and a unique notification-to-reminder constraint. These protect
repeated or overlapping runs; the existing automated tests use database
mocks and do not constitute a live PostgreSQL multi-worker stress test.
Validate concurrent execution in staging before relying on it for a
high-availability deployment. The notification bell refreshes while the
salesperson workspace is open.

## Tests

Run the relevant WhatsApp and assignment-reminder regression tests with:

```powershell
.\.venv\Scripts\python.exe -m pytest -q `
  test_whatsapp_webhook.py `
    test_whatsapp_consent.py `
  test_staff.py `
  test_whatsapp_followups.py `
  test_assignment_reminders.py
```

These tests mock Meta API calls and use isolated/fake database operations. Run
the full suite with:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

For the WhatsApp PostgreSQL integration test, provision a separate disposable
database named `whatsapp_webhook_test`, apply the project's migrations through
revision `20261107_31`, and point `WHATSAPP_WEBHOOK_TEST_DSN` at that local
database. The test refuses non-local hosts or any other database name and uses
synthetic customer records only:

```powershell
$env:WHATSAPP_WEBHOOK_TEST_DSN = 'postgresql://<local-user>:<password>@127.0.0.1:5432/whatsapp_webhook_test'
.\.venv\Scripts\python.exe -m pytest -q test_whatsapp_webhook_postgres.py
Remove-Item Env:\WHATSAPP_WEBHOOK_TEST_DSN
```

The WhatsApp follow-up persistence integration test uses a separate disposable
database named `whatsapp_followups_test` migrated through `20261116_36`. Set
`WHATSAPP_FOLLOWUPS_TEST_DSN` to its loopback PostgreSQL DSN to run
`test_whatsapp_followups_postgres.py`. The test rejects non-loopback hosts and
other database names, mocks the provider request, and removes its synthetic
records in a `finally` cleanup.

Run the follow-up persistence test separately:

```powershell
$env:WHATSAPP_FOLLOWUPS_TEST_DSN = 'postgresql://<local-user>:<password>@127.0.0.1:5432/whatsapp_followups_test'
.\.venv\Scripts\python.exe -m pytest -q test_whatsapp_followups_postgres.py
Remove-Item Env:\WHATSAPP_FOLLOWUPS_TEST_DSN
```

Do not point this test at the CRM, staging, or production database.

## Webhook mode

The project also provides a local FastAPI webhook at `GET /webhook` and `POST /webhook`. Meta must be configured separately with a public HTTPS callback URL; this local server is not automatically registered with Meta. The shared `POST /webhook` route dispatches WhatsApp Business Account payloads to the signed WhatsApp processor; `/webhooks/whatsapp` is also available as a direct WhatsApp endpoint.

Set these values in `.env` before starting the server:

- `WHATSAPP_WEBHOOK_VERIFY_TOKEN`: the private verification string configured for the dedicated `/webhooks/whatsapp` callback. It takes precedence over `META_WEBHOOK_VERIFY_TOKEN` for that route; the shared token remains available as a fallback and is unchanged for Facebook, Instagram, and legacy `/webhook`.
- `WHATSAPP_APP_SECRET`: the App Secret for the Meta App subscribed to `/webhooks/whatsapp`, used only to validate POST signatures on that dedicated route. The legacy `/webhook` route and Facebook integration continue using `META_APP_SECRET`; Instagram uses its separate `INSTAGRAM_APP_SECRET`. Leave shared Meta settings unchanged when configuring Instagram.
- `WHATSAPP_PHONE_NUMBER_ID` and `WHATSAPP_BUSINESS_ACCOUNT_ID`: the connected WhatsApp number and WABA IDs. Incoming WhatsApp events not matching these configured IDs are ignored.
- `WHATSAPP_ACCESS_TOKEN`: a private token with the required WhatsApp business messaging permission; template listing also requires WhatsApp business management access to the configured WABA. Meta permission grants are not inferred from the token being present.
- `WHATSAPP_GRAPH_API_VERSION`: required Graph API version in `vNN.N` format, used by WhatsApp messaging and automatic replies. The backend does not silently select a fallback version.
- `WHATSAPP_TOKEN_ENCRYPTION_KEY`: Fernet key used only when importing the existing WhatsApp environment-backed connection into the encrypted connection registry. Generate and configure it before using the import endpoint; this does not change the existing sender configuration.
- `META_TEST_DB_PASSWORD`: your PostgreSQL password. Leave it out of source code and never commit `.env`.
- `META_TEST_DB_NAME`: keep this as `meta_lead_test_db`.

### WhatsApp connection registry

Migrations `20261116_37` and `20261116_38` create the WhatsApp connection
registry and per-connection routing. The Sales Manager's existing
environment-backed sender remains unchanged; a registry connection is selected
only for messages explicitly attributed to that Phone Number ID. Admin status
endpoints omit access tokens. Registry status is local configuration state and
does not by itself verify that a token is accepted by Meta.

After applying the migration and setting `WHATSAPP_TOKEN_ENCRYPTION_KEY`, an
Admin may explicitly import the existing environment-backed connection with
`POST /admin/settings/integrations/whatsapp/connections/import-legacy`, sending
only `display_phone_number` in the request body. The backend encrypts the
environment token before storage and never returns it. This import does not
change the sender used by existing messaging code.

### WhatsApp Business App Coexistence

Migrations `20261116_37` and `20261116_38` must be applied before registering
or routing an additional number. `WHATSAPP_EMBEDDED_SIGNUP_ENABLED` remains
`false` by default and gates multi-connection routing, despite its legacy name.
`WHATSAPP_TOKEN_ENCRYPTION_KEY` must be configured to encrypt registry
credentials. Manual sending from coexistence connections has a separate
`WHATSAPP_COEXISTENCE_OUTBOUND_ENABLED` gate and remains disabled by default.

Onboard an existing Business App number using Meta for Developers →
WhatsApp → Production Setup → Register your WhatsApp phone number → Add new
number. The Admin-only endpoint
`POST /admin/settings/integrations/whatsapp/connections/register-dashboard`
then accepts only the confirmed `display_phone_number`, `phone_number_id`, and
`whatsapp_business_account_id`. The Dashboard access code is not an API access
token and must not be sent to this endpoint. The backend reuses the configured
`WHATSAPP_ACCESS_TOKEN`, makes read-only Graph API checks for the number's
Coexistence state, WABA membership, and the CRM app subscription, then stores
that existing token encrypted. If the existing token cannot access the new
number, verification fails without registering it; no duplicate token is
requested or created. The endpoint does not register a number with Meta,
subscribe apps, or start contact/history synchronization.

The WhatsApp Connections Admin page has been removed. Keep the Meta app's
webhook subscription configured for `messages` and the coexistence fields
required by the deployment. The existing Sales Manager environment-backed
integration remains the fallback and is not changed by this process.
Migration `20261116_39` adds the nullable `lead_messages.whatsapp_referral`
JSONB column. Incoming webhook referral objects are stored intact on the same
message row as the lead and WhatsApp connection, preserving Meta fields such as
`source_type`, `source_id`, `headline`, `body`, and `ctwa_clid`. Apply this
migration before deploying the updated webhook parser; no migration is applied
automatically by the application.

Start the local webhook server with:

```powershell
python test_meta_lead.py --webhook
```

Meta webhook verification uses `GET /webhook` with `hub.mode`, `hub.verify_token`, and `hub.challenge`. Lead events are received at `POST /webhook`; the server retrieves each lead from Meta using `leadgen_id`, maps it, and saves it to `public.leads`. The legacy `/webhook` WhatsApp dispatcher retains `META_APP_SECRET` signature validation. The dedicated `/webhooks/whatsapp` callback uses `WHATSAPP_APP_SECRET` for POST signatures and `WHATSAPP_WEBHOOK_VERIFY_TOKEN` for GET verification, and stores messages in `public.leads` and `public.lead_messages`. The existing `meta_leads` table is retained for the standalone test commands and is not used as the destination for webhook leads. Duplicate webhook deliveries are ignored using `public.leads.meta_leadgen_id` for Meta lead forms and the WhatsApp processed-message records for WhatsApp.
