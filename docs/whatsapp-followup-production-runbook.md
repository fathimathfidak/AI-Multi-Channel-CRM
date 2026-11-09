# WhatsApp follow-up deployment and recovery runbook

**Preparation only. No production database was inspected or modified, no
migration was applied to a shared system, no worker was started, and both
automation flags must remain `false` until each approval gate is complete.**

Use the companion documents for owner decisions and source-level checks:

- [`whatsapp-final-approval-packet.md`](./whatsapp-final-approval-packet.md)
  contains proposed consent wording, the proposed evidence-retention period,
  and required business/legal/privacy approvals. All are pending.
- [`whatsapp-template-admin-guide.md`](./whatsapp-template-admin-guide.md)
  describes the supported JSON configuration and the Meta evidence an
  administrator must verify. No actual approved templates are configured.
- [`whatsapp-revocation-policy-decision.md`](./whatsapp-revocation-policy-decision.md)
  records current revocation behavior and the unresolved policy-owner
  decisions.
- [`whatsapp-dba-least-privilege-checklist.md`](./whatsapp-dba-least-privilege-checklist.md)
  provides read-only catalog SQL and separates migration source facts from
  deployment-specific DBA verification.

## Current implementation facts

- The Alembic chain is linear through `20261107_31`. Revisions 30 and 31 were
  applied successfully to disposable PostgreSQL 17 databases; the full chain
  through revision 29 had previously been rehearsed on disposable PostgreSQL.
  The repository source has a single head at `20261107_31`; this does not
  establish the revision or privilege state of any deployment database.
  Revisions 18 onward are forward-only.
- `consent_owner` and `consent_runtime` must be provisioned before the consent
  migrations. Migrations set the consent objects/functions to the owner and
  grant selected access to `consent_runtime`; they do not grant broad access to
  `PUBLIC`.
- The follow-up worker uses the normal `DATABASE_URL` from its own process
  environment. Run it with a dedicated database role and a process-specific
  secret environment, rather than copying the API's broader database
  credentials. Set `WHATSAPP_FOLLOWUP_DB_ROLE` to the exact login role used by
  the worker. Readiness now fails unless the connection role matches, is
  non-superuser/non-createdb/non-createrole/non-BYPASSRLS, inherits
  `consent_runtime`, and passes revision, ownership, schema, table and
  classifier checks. It requires `SELECT` on `public.alembic_version` for the
  head check. The migration does not create that runtime role or grant
  follow-up DML automatically.
- The worker needs only the relations/functions it uses: reads of leads,
  active assignments/users, verified inbound provenance, consent campaign and
  evidence/global STOP state; DML limited to follow-up sequence/stage claims
  and outcomes; outgoing `lead_messages` inserts; manual-attempt stale-outcome
  updates; and `EXECUTE` on the existing opt-out classifier. Derive and review
  exact column/table grants against the deployed catalog and current SQL before
  issuing any grants. Do not grant `PUBLIC`, schema `CREATE`, or blanket
  database ownership to a runtime role.
- A disposable full-chain migration from `20261015_14` to `20261107_31`
  required a temporary `CREATE` privilege on the target database for
  `consent_owner` while installing `pgcrypto`. The test revoked that privilege
  immediately after migration. An authorized DBA must confirm the requirement
  for the target PostgreSQL version and, if needed, grant it only for the
  migration window and revoke it immediately afterward. Do not leave
  database-level `CREATE` on `consent_owner` or grant it to a runtime role.
- `consent_runtime` is the narrow consent function role and is not by itself
  the worker role. The worker login must inherit it for the narrowly granted
  consent reads and classifier execution, in addition to independently
  approved follow-up DML. Do not give the worker membership in
  `consent_owner`.
- Worker readiness verifies one `alembic_version` value at `20261107_31`,
  required relations, current role identity/restrictions, selected read/write
  capabilities, consent table ownership, `consent_crypto` and `pgcrypto`
  ownership, no PUBLIC table grants on required relations, and the opt-out
  classifier owner/search path/execute permission. Readiness failure prevents
  the wrapper from starting the loop. It is not a substitute for the complete
  DBA ACL/function audit.
- Worker logs are JSON lines on stdout and, when configured, a rotating file.
  Set `WHATSAPP_CUSTOMER_FOLLOWUP_ALERT_WEBHOOK_URL` to an approved HTTPS alert
  receiver to deliver allowlisted operational events. Payloads exclude
  customer phone numbers, message bodies, access tokens, and endpoint values.
  Without a configured sink events are emitted as critical structured logs;
  that is not proof of alert delivery.

## Approval gates before rollout

1. Complete and approve the pending consent wording and retention items in
   [`whatsapp-consent-policy-proposal.md`](./whatsapp-consent-policy-proposal.md).
2. Obtain actual Meta approval evidence for each outside-window stage template;
   supply exact approved name, language, approval reference, component layout,
   and ordered parameter sources. No template definition ships in this repo.
3. Decide and document the intended First Auto Reply behavior for
   campaign-scoped staff revocations. Current behavior conservatively blocks
   First Auto Reply if any campaign revocation remains unresolved for the
   canonical customer.
4. Approve a migration window, backup/recovery owner, runtime roles/grants,
   worker service account, alert routing, and an activation/change ticket.
5. Confirm the application and worker environment both have:

   ```text
   WHATSAPP_INITIAL_AUTO_REPLY_ENABLED=false
   WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED=false
   ```

### Approved-template configuration supplied by the administrator

Set `WHATSAPP_CUSTOMER_FOLLOWUP_APPROVED_TEMPLATES_JSON` only after a messaging
administrator verifies actual approval in the relevant Meta WhatsApp Business
account. The value is a JSON object keyed by `"1"` and/or `"2"`. Each present
entry must contain exactly:

- `name`: the actual Meta-approved template name.
- `language`: the approved language/locale code.
- `approval_reference`: an internal evidence key for the Meta approval record.
- `approved`: boolean `true`, set only after that verification.
- `components`: ordered component list. Each component has `type` (`body` or
  `header`) and ordered `parameters`, each containing one `source`.

The only allowed sources are `business_display_name`, `customer_first_name`,
`followup_message`, and `salesperson_first_name`. Configure parameter order
and component placement to match the actual Meta-approved template exactly.
Do not include credentials or customer data in this JSON. No placeholder
template names or sample approved definitions are provided. If a stage has no
entry, configuration is malformed, or a required value cannot be resolved,
that stage is skipped; free-form text is never substituted outside the
24-hour service window.

## Read-only preflight and migration commands

Run these only in an explicitly authorized deployment window. Provision a
protected libpq service file and passfile with restrictive ACLs through the
deployment secret manager. The service file contains the approved host,
database, and username; the passfile contains the password. Do not put a
password in `DATABASE_URL`, a command-line argument, task XML, or logs.

```powershell
$env:WHATSAPP_INITIAL_AUTO_REPLY_ENABLED = "false"
$env:WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED = "false"
$env:PGSERVICEFILE = "C:\ProgramData\CRM\secrets\pg_service.conf"
$env:PGPASSFILE = "C:\ProgramData\CRM\secrets\pgpass.conf"
$env:PGSERVICE = "crm-whatsapp-rollout"
$env:DATABASE_URL = "postgresql+psycopg:///?service=crm-whatsapp-rollout"

psql "service=crm-whatsapp-rollout" -X -v ON_ERROR_STOP=1 -c `
  "SELECT current_database(), current_user, inet_server_addr(), inet_server_port(), version();"
psql "service=crm-whatsapp-rollout" -X -v ON_ERROR_STOP=1 -c `
  "SELECT version_num FROM public.alembic_version;"
```

Verify database identity, server, current Alembic revision, role membership,
available disk, lock/maintenance window, and a tested restore destination
before proceeding. Do not run these commands against an unapproved shared or
production target.

The disposable full-chain migration needed database-level `CREATE` for
`consent_owner` to install `pgcrypto`. Confirm this against the exact
PostgreSQL version and extension state first. If the authorized DBA determines
it is required, apply it only for the migration window and revoke it in the
same controlled change:

```sql
GRANT CREATE ON DATABASE "APPROVED_TARGET_DATABASE" TO consent_owner;
-- Run the single approved Alembic upgrade from the migration identity.
REVOKE CREATE ON DATABASE "APPROVED_TARGET_DATABASE" FROM consent_owner;
```

Run the revoke after either successful migration or an aborted attempt, and
verify `has_database_privilege('consent_owner', current_database(), 'CREATE')`
is false. Never leave this permission on the runtime role.

Create and verify an encrypted, access-controlled custom-format backup:

```powershell
$backup = "D:\APPROVED_BACKUP_LOCATION\crm-pre-whatsapp-followup.dump"
pg_dump --format=custom --file $backup --dbname "service=crm-whatsapp-rollout"
if ($LASTEXITCODE -ne 0) { throw "Database backup failed" }
pg_restore --list $backup
if ($LASTEXITCODE -ne 0) { throw "Backup archive verification failed" }
```

A successful archive listing is not a restore test. Restore to a new,
disposable database and verify application-critical tables before approving
the migration window. Preserve the backup under the approved retention policy.
Use a separate isolated recovery environment and a service entry pointing to
that environment for the restore rehearsal:

```powershell
$restoreDatabase = "crm_whatsapp_restore_rehearsal"
createdb --maintenance-db "service=crm-whatsapp-restore-admin" $restoreDatabase
if ($LASTEXITCODE -ne 0) { throw "Restore rehearsal database creation failed" }
pg_restore --exit-on-error --dbname "service=crm-whatsapp-restore-rehearsal" $backup
if ($LASTEXITCODE -ne 0) { throw "Restore rehearsal failed" }
psql "service=crm-whatsapp-restore-rehearsal" -X -v ON_ERROR_STOP=1 -c `
  "SELECT version_num FROM public.alembic_version;"
```

The restore service must resolve only to the isolated recovery environment,
never the source database. Verify restored schema, ownership, application
read paths, and recovery evidence before recording the rehearsal.

After review and authorization, apply forward migrations once from the release
environment:

```powershell
.\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini current
.\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini upgrade head
.\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini current
```

The verified expected head is `20261107_31`. Do not run concurrent Alembic
upgrades from application startup or multiple deploy jobs.

## Post-migration verification

```powershell
psql "service=crm-whatsapp-rollout" -X -v ON_ERROR_STOP=1 -c `
  "SELECT version_num FROM public.alembic_version;"
psql "service=crm-whatsapp-rollout" -X -v ON_ERROR_STOP=1 -c `
  "SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_name LIKE 'whatsapp_%' ORDER BY table_name;"
psql "service=crm-whatsapp-rollout" -X -v ON_ERROR_STOP=1 -c `
  "SELECT column_name, data_type, is_nullable FROM information_schema.columns WHERE table_schema='public' AND table_name='whatsapp_customer_followup_stages' ORDER BY ordinal_position;"
psql "service=crm-whatsapp-rollout" -X -v ON_ERROR_STOP=1 -c `
  "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname='public' AND tablename IN ('whatsapp_customer_followup_sequences','whatsapp_customer_followup_stages','whatsapp_manual_send_attempts') ORDER BY tablename,indexname;"
psql "service=crm-whatsapp-rollout" -X -v ON_ERROR_STOP=1 -c `
  "SELECT conrelid::regclass, conname, pg_get_constraintdef(oid) FROM pg_constraint WHERE connamespace='public'::regnamespace AND conrelid::regclass::text LIKE 'whatsapp_%' ORDER BY 1,2;"
psql "service=crm-whatsapp-rollout" -X -v ON_ERROR_STOP=1 -c `
  "SELECT n.nspname, c.relname, pg_get_userbyid(c.relowner) AS owner, c.relacl FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname IN ('public','consent_crypto') AND (c.relname LIKE 'whatsapp_%' OR c.relname LIKE '%whatsapp%') ORDER BY 1,2;"
psql "service=crm-whatsapp-rollout" -X -v ON_ERROR_STOP=1 -c `
  "SELECT n.nspname, p.proname, pg_get_function_identity_arguments(p.oid) AS args, pg_get_userbyid(p.proowner) AS owner, p.prosecdef, p.proacl FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname IN ('public','consent_crypto') AND p.proname LIKE '%whatsapp%' ORDER BY 1,2,3;"
psql "service=crm-whatsapp-rollout" -X -v ON_ERROR_STOP=1 -c `
  "SELECT tgrelid::regclass, tgname, pg_get_triggerdef(oid) FROM pg_trigger WHERE NOT tgisinternal AND tgrelid::regclass::text LIKE 'whatsapp_%' ORDER BY 1,2;"
psql "service=crm-whatsapp-rollout" -X -v ON_ERROR_STOP=1 -c `
  "SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolcanlogin FROM pg_roles WHERE rolname IN ('consent_owner','consent_runtime') ORDER BY rolname;"
```

Have the DBA compare every function/table owner, ACL, trigger, and dependency
with the migration definitions. Test `has_table_privilege` and
`has_function_privilege` for the actual API, webhook, and worker login roles.
In particular verify the `consent_crypto` schema usage, the SECURITY DEFINER
function ownership/search paths, and that no unwanted `PUBLIC EXECUTE` or
`PUBLIC` table rights exist. Migration commands in this repository do not
prove that a deployment's external role provisioning or memberships are
correct.

## Windows Task Scheduler worker

The disabled import template is
[`../deploy/windows/whatsapp-customer-followup-task.xml`](../deploy/windows/whatsapp-customer-followup-task.xml);
the disabled one-minute watchdog template is
[`../deploy/windows/whatsapp-customer-followup-health-task.xml`](../deploy/windows/whatsapp-customer-followup-health-task.xml);
their runner is
[`../scripts/run_whatsapp_customer_followups.ps1`](../scripts/run_whatsapp_customer_followups.ps1).
The XML uses a fixed install location at `C:\ProgramData\CRM\app`, the built-in
`NT AUTHORITY\LOCAL SERVICE` account, `IgnoreNew` single-instance policy, a
one-minute restart delay (five retries), and disabled task state. `RemoteSigned`
is not used: both task actions use `AllSigned`. The production wrapper must be
signed by the organization's trusted code-signing certificate and the signer
must be trusted by the host. This repository does not contain that private
certificate and the checked-in wrapper is unsigned; the tasks must remain
disabled until an authorized release operator signs and verifies the installed
artifact. Protect the install directory so only trusted release administrators
can write it, and grant the service account read/execute access. Give the
service account write access only to the log/heartbeat directory and read
access to its protected `.env`. Do not place tokens or database passwords in
XML or arguments.

The worker wrapper writes a JSONL log and an atomic JSON heartbeat in the
protected log directory. The separate disabled watchdog task runs every
minute and checks heartbeat age, process liveness, and database readiness;
alert on any nonzero task result, missed heartbeat, or worker-task restart
exhaustion. The task templates and wrapper have not been registered or
started.

Authorized release procedure (not executed during this preparation):

```powershell
$app = "C:\ProgramData\CRM\app"
$script = Join-Path $app "scripts\run_whatsapp_customer_followups.ps1"
$certificate = Get-Item "Cert:\LocalMachine\My\<APPROVED_CODE_SIGNING_THUMBPRINT>"
if (-not $certificate.HasPrivateKey) { throw "Signing certificate has no private key" }
Set-AuthenticodeSignature -FilePath $script -Certificate $certificate `
  -TimestampServer "<APPROVED_TIMESTAMP_SERVICE_URL>"
if ((Get-AuthenticodeSignature -FilePath $script).Status -ne "Valid") {
  throw "Worker wrapper signature verification failed"
}
icacls $app /inheritance:r /grant:r `
  "SYSTEM:(OI)(CI)F" "Administrators:(OI)(CI)F" `
  "NT AUTHORITY\LOCAL SERVICE:(OI)(CI)RX"
icacls (Join-Path $app "logs") /grant:r `
  "NT AUTHORITY\LOCAL SERVICE:(OI)(CI)M"
icacls (Join-Path $app ".env") /inheritance:r /grant:r `
  "SYSTEM:F" "Administrators:F" "NT AUTHORITY\LOCAL SERVICE:R"

$workerXml = Get-Content -Raw (Join-Path $app "deploy\windows\whatsapp-customer-followup-task.xml")
$healthXml = Get-Content -Raw (Join-Path $app "deploy\windows\whatsapp-customer-followup-health-task.xml")
Register-ScheduledTask -TaskName "\CRM\WhatsAppCustomerFollowup" -Xml $workerXml -Force
Register-ScheduledTask -TaskName "\CRM\WhatsAppCustomerFollowupHealth" -Xml $healthXml -Force
Get-ScheduledTask "\CRM\WhatsAppCustomerFollowup"
Get-ScheduledTask "\CRM\WhatsAppCustomerFollowupHealth"
```

Replace only the certificate thumbprint and approved timestamp service with
organization-controlled values. Verify both registered tasks remain disabled;
do not use `Start-ScheduledTask` as part of this procedure. Sign the release
artifact in a controlled signing pipeline, not on a developer workstation.

The wrapper runs the worker's database readiness check before starting the
loop. The worker logs cycle outcomes and recovers at the top-level after
exceptions. A DB outage leaves work persistent; stale `processing` stages
become `unknown`, never pending, after the stale threshold. The worker does
not hold DB locks over Meta requests. `IgnoreNew` is recommended even though
database claims are concurrency-safe.

Monitor Task Scheduler last-run/result and process liveness separately from
database readiness. Collect worker stdout/stderr and the rotated log. Configure
the HTTPS alert receiver in the protected environment and verify a synthetic
test event in its test channel before enabling the task. Alert
on task exit/restart exhaustion, `event=worker_cycle_failed`,
`event=database_readiness_failed`, repeated database failures, any stale
claim/manual-attempt recovery, definite Meta failures, uncertain Meta
outcomes, and an approved-volume threshold breach. Do not log access tokens or
complete phone numbers.

Readiness probes (no claim and no send):

```powershell
.\.venv\Scripts\python.exe -m backend.whatsapp_customer_followups --health-check
.\.venv\Scripts\python.exe -m backend.whatsapp_customer_followups --process-health-check
```

The process probe requires the configured heartbeat path, a fresh heartbeat,
a live worker process, and database readiness. The wrapper configures
`WHATSAPP_CUSTOMER_FOLLOWUP_HEARTBEAT_FILE` automatically for the Windows
tasks.

Required worker environment includes:

```text
WHATSAPP_INITIAL_AUTO_REPLY_ENABLED=false
WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED=false
WHATSAPP_FOLLOWUP_DB_ROLE=<exact dedicated login role>
WHATSAPP_CUSTOMER_FOLLOWUP_ALERT_MAX_SENDS_PER_CYCLE=25
WHATSAPP_CUSTOMER_FOLLOWUP_ALERT_WEBHOOK_URL=<approved HTTPS alert receiver>
WHATSAPP_CUSTOMER_FOLLOWUP_LOG_FILE=<protected absolute JSONL path>
WHATSAPP_CUSTOMER_FOLLOWUP_HEARTBEAT_FILE=<protected absolute heartbeat path>
```

The worker login must inherit `consent_runtime` and receive only the separately
reviewed follow-up permissions. The alert receiver should be network-allowlisted
and configured without credentials in its URL. Alert delivery is best effort;
monitor `operational_alert_delivery_failed` and
`operational_alert_unrouted` events.

Diagnosis/restart procedure:

1. Disable the named task and confirm no worker process remains.
2. Keep both automation flags false; capture logs and record the deployment
   revision, database, task exit code, stage/attempt IDs, and error types.
3. Run the readiness probe with the worker's protected environment and
   inspect DB connectivity, Alembic head, required objects, and runtime grants.
4. Inspect stale `processing`, `unknown`, and failed stages; compare provider
   evidence manually. Never reset an uncertain stage to pending or resend it.
5. For confirmed late acceptance, use only an approved reviewed reconciliation
   procedure; retain the sequence as terminal and never schedule a later stage.
6. Correct the root cause, verify readiness and alerting, then obtain a new
   change approval before enabling/restarting the task.
7. Gracefully stop with Task Scheduler's stop action. The worker has no
   shutdown signal handler; on service stop it exits with the Python process,
   and PostgreSQL state/stale-claim recovery prevents automatic resend.

## Rollback and recovery limits

WhatsApp consent, follow-up, manual-attempt, and audit migrations are
forward-only; downgrade raises an error. Do not attempt destructive rollback
or drop tables/columns. If verification fails, keep automation disabled,
stop the worker, preserve the database and evidence, and apply a reviewed
forward corrective migration. Restore the pre-migration backup only under the
approved disaster-recovery plan after assessing post-backup writes and
message-history consistency. Database restore cannot retract messages already
accepted by Meta; reconcile external outcomes before any restart.

## Controlled rollout order

1. Obtain every approval listed above; supply only real Meta-approved template
   details and required consent material.
2. Rehearse the full migration from the actual current revision on a disposable
   PostgreSQL instance; run integration/concurrency tests and catalog/ACL
   verification.
3. Complete the production backup/restore check, role provisioning, exact
   grants review, and signed worker configuration review.
4. Deploy code and migrate in the approved window with both flags false.
5. Verify the migration head, schema/ACL catalog, application regressions,
   worker health check, disabled task state, and alert delivery.
6. Obtain separate written activation approval, choose one small monitored
   campaign, and enable only the approved feature flag through change
   management. Do not enable First Auto Reply unless its revocation policy is
   also approved.
7. Monitor the first run, verify provider IDs and CRM history, and stop the
   task/disable flags immediately on any unknown outcome, unexpected volume,
   consent issue, or stale claim. Never automatically retry uncertain sends.
