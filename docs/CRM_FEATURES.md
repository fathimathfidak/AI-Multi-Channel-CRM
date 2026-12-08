# CRM Feature Inventory

**Jira:** CRM-9 — Create list of features  
**Inspection basis:** Current repository source snapshot, including the existing working-tree changes present during inspection.  
**Purpose:** Record what is implemented in this codebase, not proposed or future functionality.

## Scope and status key

This inventory follows the frontend pages, FastAPI routers, authorization dependencies, SQL table references and migrations, integration handlers, job entry points, and available tests. `.env` and other credential-bearing files were not read or reproduced. No source was changed other than adding this document; no database was queried or changed, and no migrations, tests, or deployments were run.

The repository contains uncommitted changes at inspection time. Findings describe the source as found, not necessarily a deployed release. Migration files and test files are evidence of intended schema/behavior, but do not establish that migrations have run or external services are connected in a particular environment.

| Status | Meaning |
|---|---|
| **Fully implemented** | A working UI/API or backend operation is present in source. Normal runtime infrastructure and data are still required. |
| **Partially implemented** | Only some operations, roles, data paths, or workflow stages exist. |
| **UI only** | A screen or control exists but there is no corresponding implemented operation for that behavior. |
| **Backend implemented** | An API/service exists, but no matching user-facing CRM page was found. |
| **Requires external configuration** | Integration code exists, but actual service operation depends on configured credentials, subscriptions, provider accounts, or deployment setup. |
| **Not implemented** | A visible control or implied capability has no functioning implementation in the inspected source. |

## 1. Complete module list

| Module | Main roles | Status |
|---|---|---|
| Authentication, registration, and role access | Admin, Business Manager, Sales Person | Fully implemented for password-based login and staff registration |
| Admin dashboard and analytics | Admin | Fully implemented |
| User and team management | Admin | Fully implemented |
| Business Manager workspace | Business Manager | Fully implemented for assigned-team view and tasks |
| Sales Person workspace | Sales Person | Fully implemented for assigned leads, tasks, notifications, and messaging |
| Lead intake and lead list | Admin; Sales Person sees assigned leads; Business Manager sees team leads | Fully implemented, with integration-dependent intake paths |
| Lead assignment and reassignment | Admin; automatic assignment on intake | Fully implemented |
| Lead details and follow-ups | Admin, assigned Sales Person | Fully implemented |
| Task management | Admin, Business Manager; Sales Person completes assigned tasks | Fully implemented |
| Sales, payments, and products | Admin | Sales and product APIs implemented; payments view is a partial sales-data view |
| Email | Admin, Sales Person | Requires SMTP configuration |
| WhatsApp messaging, connections, and consent | Admin, Sales Person, customer consent flow | Requires Meta configuration; some follow-up sending is feature-flagged |
| Facebook Pages and publishing | Admin | Requires external configuration |
| Instagram accounts, media, publishing, and comment handling | Admin | Requires external configuration |
| Meta Lead Ads intake | System webhook; Admin manages resulting leads | Requires external configuration |
| Google Business reviews | Google-account flow and review UI | Requires Google configuration; review endpoints are user-ID scoped |
| Social-media post registry | Admin | Fully implemented for CRM-side record management |
| Notifications and reminders | Sales Person; reminder generation is automated | Follow-up reminders implemented; assignment-reminder delivery is disabled |
| AI lead-priority scoring | Admin and Sales Person can view score; scoring input writes are role-scoped | Partially implemented / experimental synthetic-trained model |
| Product comment reply assistant | Facebook and Instagram comment webhooks | Requires provider configuration; LLM path requires local Ollama if used |
| Settings and configuration | Admin | Profile/password settings implemented; integration setup requires provider configuration |

## 2. Detailed feature register

### Authentication, registration, and authorization

**Feature:** Password login, JWT sessions, staff self-registration, and role separation.  
**Description and operations:** Active users authenticate using normalized email and password; passwords are hashed and verified. API access uses short-lived HS256 bearer tokens and rechecks the user's current active status. Supported roles are Admin (type 1), Business Manager (type 2), and Sales Person (type 3). Public registration accepts only the staff roles. Staff login can be restricted to staff accounts.  
**Roles:** Admin, Business Manager, Sales Person. Admin creation is through administrator provisioning; the public registration forms are for the latter two roles.  
**Frontend:** [`frontend/app/page.tsx`](../frontend/app/page.tsx), [`frontend/app/staff-login/page.tsx`](../frontend/app/staff-login/page.tsx), [`frontend/app/register/page.tsx`](../frontend/app/register/page.tsx), [`frontend/app/register/business-manager/page.tsx`](../frontend/app/register/business-manager/page.tsx), [`frontend/app/register/sales-person/page.tsx`](../frontend/app/register/sales-person/page.tsx).  
**API:** `POST /auth/login`, `POST /auth/register`, `GET /admin/me`, `GET /health`. Google OAuth routes are documented separately below.  
**Tables:** `users`, `user_types`.  
**Status:** **Fully implemented** for password-based flows. The login page's “Forgot password?” button has no action handler and is **Not implemented**.

**Feature:** Admin profile and password settings.  
**Operations:** Read/update the authenticated Admin profile; change password after checking the current password and matching confirmation.  
**Roles:** Admin only.  
**Frontend:** [`frontend/app/admin/settings/page.tsx`](../frontend/app/admin/settings/page.tsx), [`frontend/app/admin/settings/change-password/page.tsx`](../frontend/app/admin/settings/change-password/page.tsx).  
**API:** `GET /admin/settings/profile`, `PATCH /admin/settings/profile`, `POST /admin/settings/change-password`.  
**Tables:** `users`.  
**Status:** **Fully implemented**.

### Admin user, team, and assignment management

**Feature:** Business Manager administration.  
**Operations:** Paginated/searchable listing; status and archived filtering; create, read, edit, and soft-delete; list active Sales Person assignments and eligible unassigned people; assign/unassign Sales Persons with retained assignment history. A Sales Person can have only one active Business Manager assignment.  
**Roles:** Admin only.  
**Frontend:** [`frontend/app/admin/business-managers/page.tsx`](../frontend/app/admin/business-managers/page.tsx), [`frontend/app/admin/business-managers/new/page.tsx`](../frontend/app/admin/business-managers/new/page.tsx), [`frontend/app/admin/business-managers/[id]/edit/page.tsx`](../frontend/app/admin/business-managers/[id]/edit/page.tsx).  
**API:** `GET/POST /admin/business-managers`; `GET/PATCH/DELETE /admin/business-managers/{user_id}`; `GET/POST /admin/business-managers/{business_manager_id}/assignments`; `DELETE /admin/business-managers/{business_manager_id}/assignments/{sales_person_id}`.  
**Tables:** `users`, `business_manager_assignments`.  
**Status:** **Fully implemented**.

**Feature:** Sales Person administration.  
**Operations:** Paginated/searchable listing with status filter; create, read, edit, and soft-delete.  
**Roles:** Admin only.  
**Frontend:** [`frontend/app/admin/sales-persons/page.tsx`](../frontend/app/admin/sales-persons/page.tsx), [`frontend/app/admin/sales-persons/new/page.tsx`](../frontend/app/admin/sales-persons/new/page.tsx), [`frontend/app/admin/sales-persons/[id]/edit/page.tsx`](../frontend/app/admin/sales-persons/[id]/edit/page.tsx).  
**API:** `GET/POST /admin/sales-persons`; `GET/PATCH/DELETE /admin/sales-persons/{user_id}`.  
**Tables:** `users`.  
**Status:** **Fully implemented**.

### Lead management, assignment, details, and follow-ups

**Feature:** Admin lead list and lead maintenance.  
**Operations:** Paginated lead search and filtering by market source, priority, date, and assignment state; add a lead; edit and delete a lead; view message text; retrieve lookup options. Manual lead creation validates phone/email, records a manual source, and assigns the lead through the assignment flow.  
**Roles:** Admin.  
**Frontend:** [`frontend/app/admin/leads/page.tsx`](../frontend/app/admin/leads/page.tsx).  
**API:** `GET/POST /admin/leads`; `PATCH/DELETE /admin/leads/{lead_id}`; `GET /admin/lead-options`; `GET /admin/whatsapp/unlinked-messages`; `POST /admin/leads/{lead_id}/canonical-phone-review`. The unlinked-message and identity-review operations are backend/admin workflow endpoints; a corresponding dedicated frontend workflow was not found.  
**Tables:** `leads`, `market_sources`, `priority`, `users`, `lead_assignments`; WhatsApp message tables for the unlinked-message workflow.  
**Status:** **Fully implemented** for ordinary lead list/create/edit/delete; **Backend implemented** for identity review and unlinked-message review.

**Feature:** Lead assignment and reassignment.  
**Operations:** New lead intake is assigned to an active Sales Person using a database-backed arrival sequence (four leads per person before rotation); assignment rows and a “New Lead Assigned” notification are created. Admins can reassign from lead details; role-specific views use current assignments.  
**Roles:** Admin can reassign; automation assigns new leads; Sales Person receives own assignments.  
**Frontend:** Assignment controls on [`frontend/app/admin/leads/[id]/page.tsx`](../frontend/app/admin/leads/%5Bid%5D/page.tsx); Sales Person leads at [`frontend/app/sales-person/leads/page.tsx`](../frontend/app/sales-person/leads/page.tsx).  
**API:** `PATCH /admin/leads/{lead_id}/assignment`; assignment is also invoked internally by manual lead creation and Meta lead intake.  
**Tables:** `lead_assignments`, `lead_arrival_rotation_seq`, `leads`, `users`, `notification_table`.  
**Status:** **Fully implemented**.

**Feature:** Role-scoped lead details and follow-ups.  
**Operations:** Read/edit lead details; Admin can reassign; create and edit follow-ups with title, scheduled time, discussion points, summary, and completion state. Sales Person detail access is checked against the current owner. Lead score/classification appears on both Admin and Sales Person detail screens.  
**Roles:** Admin; Sales Person for leads assigned to them. Business Managers can see team lead lists but have no matching lead-detail/follow-up API or UI in this source.  
**Frontend:** [`frontend/app/admin/leads/[id]/page.tsx`](../frontend/app/admin/leads/%5Bid%5D/page.tsx), [`frontend/app/sales-person/leads/[id]/page.tsx`](../frontend/app/sales-person/leads/%5Bid%5D/page.tsx).  
**API:** Admin: `GET/PATCH /admin/leads/{lead_id}/details`, `PATCH /admin/leads/{lead_id}/assignment`, `POST /admin/leads/{lead_id}/follow-ups`, `PATCH /admin/leads/{lead_id}/follow-ups/{follow_id}`. Sales Person: `GET/PATCH /staff/sales-person/leads/{lead_id}/details`, `POST /staff/sales-person/leads/{lead_id}/follow-ups`, `PATCH /staff/sales-person/leads/{lead_id}/follow-ups/{follow_id}`.  
**Tables:** `leads`, `users`, `market_sources`, `priority`, `lead_assignments`, `follow_ups`, `follow_up_types`, `follow_up_status`, `follow_up_purpose`, `notification_table`, `crm_timestamp_metadata`.  
**Status:** **Fully implemented** for Admin and assigned Sales Person workflows.

### Business Manager and Sales Person workspaces

**Feature:** Business Manager dashboard and team oversight.  
**Operations:** Dashboard summarizes active team activity, assigned leads, pipeline, follow-ups, tasks, and recent activity for the selected reporting period. Team list is searchable and paginated; a manager can view the lead list for an assigned Sales Person. Scope is restricted to that manager's active team.  
**Roles:** Business Manager.  
**Frontend:** [`frontend/app/business-manager/page.tsx`](../frontend/app/business-manager/page.tsx), [`frontend/app/business-manager/sales-persons/page.tsx`](../frontend/app/business-manager/sales-persons/page.tsx), [`frontend/app/business-manager/sales-persons/[id]/leads/page.tsx`](../frontend/app/business-manager/sales-persons/%5Bid%5D/leads/page.tsx).  
**API:** `GET /business-manager/dashboard` (router prefix `/business-manager/dashboard`); `GET /staff/business-manager/me`; `GET /staff/business-manager/sales-persons`; `GET /staff/business-manager/sales-persons/{sales_person_id}/leads`.  
**Tables:** `users`, `business_manager_assignments`, `lead_assignments`, `leads`, `sales`, `follow_ups`, `tasks`, `notification_table`, `crm_timestamp_metadata`.  
**Status:** **Fully implemented** for dashboard, team roster, and team lead list. Manager does not get the Admin's Sales Person CRUD or lead-editing operations.

**Feature:** Sales Person dashboard, assigned leads, and tasks.  
**Operations:** Personal dashboard with period-based summaries, pipeline, follow-ups, tasks, notifications, and recent activity; searchable/filtered own lead list; task list/detail and completion status. Sales Person task scope is restricted to their assigned task IDs.  
**Roles:** Sales Person.  
**Frontend:** [`frontend/app/sales-person/page.tsx`](../frontend/app/sales-person/page.tsx), [`frontend/app/sales-person/leads/page.tsx`](../frontend/app/sales-person/leads/page.tsx), [`frontend/app/sales-person/tasks/page.tsx`](../frontend/app/sales-person/tasks/page.tsx), [`frontend/app/sales-person/tasks/[id]/page.tsx`](../frontend/app/sales-person/tasks/%5Bid%5D/page.tsx).  
**API:** `GET /sales-person/dashboard`; `GET /staff/sales-person/me`; `GET /staff/sales-person/lead-options`; `GET /staff/sales-person/leads`; `GET/PATCH /sales-person/tasks`; `GET /sales-person/tasks/{task_id}`.  
**Tables:** `users`, `leads`, `lead_assignments`, `market_sources`, `priority`, `tasks`, `task_types`, `notification_table`, `notification_types`, `sales`, `follow_ups`, `crm_timestamp_metadata`.  
**Status:** **Fully implemented**.

### Task management, notifications, and reminders

**Feature:** Admin and Business Manager task management.  
**Operations:** Create, list, view, edit, and delete tasks; assign tasks to one or more Sales Persons (Admin) or team members (Business Manager); select task type and priority; update task status. Assignment can create task notifications. Sales Persons can mark assigned tasks complete/pending.  
**Roles:** Admin, Business Manager, Sales Person (assigned tasks only).  
**Frontend:** Admin [`frontend/app/admin/tasks/page.tsx`](../frontend/app/admin/tasks/page.tsx), create/edit pages under `frontend/app/admin/tasks/`; Business Manager [`frontend/app/business-manager/tasks/page.tsx`](../frontend/app/business-manager/tasks/page.tsx) and `TaskForm.tsx`; Sales Person task pages listed above.  
**API:** Admin `/admin/tasks` (`GET/POST`), `/admin/tasks/options` (`GET`), `/admin/tasks/{task_id}` (`GET/PATCH/DELETE`). Business Manager `/business-manager/tasks` (`GET/POST`), `/business-manager/tasks/options` (`GET`), `/business-manager/tasks/{task_id}` (`GET/PATCH/DELETE`). Sales Person `/sales-person/tasks` (`GET`), `/sales-person/tasks/{task_id}` (`GET/PATCH`).  
**Tables:** `tasks`, `task_types`, `priority`, `users`, `notification_table`, `notification_types`, `crm_timestamp_metadata`.  
**Status:** **Fully implemented**.

**Feature:** In-app Sales Person notifications.  
**Operations:** View notifications and mark them read or unread. Sources include new lead assignment, task assignment, and follow-up reminders.  
**Roles:** Sales Person; Admin/Business Manager may generate some notification records through their actions but do not have this notification inbox API.  
**Frontend:** Sales Person dashboard; notification UI is included in [`frontend/app/sales-person/page.tsx`](../frontend/app/sales-person/page.tsx).  
**API:** `GET /sales-person/notifications`; `PATCH /sales-person/notifications/{notification_id}/read`; `PATCH /sales-person/notifications/{notification_id}/unread`.  
**Tables:** `notification_table`, `notification_types`, `lead_assignment_reminders`, `leads`, `tasks`, `follow_ups`.  
**Status:** **Fully implemented** for the Sales Person inbox.

**Feature:** Scheduled follow-up reminder notifications.  
**Operations:** A scheduled worker checks manual CRM follow-ups due within the next ten minutes and creates a single notification for the lead's current active Sales Person; completed/cancelled follow-ups and duplicate reminders are skipped. The systemd timer source is configured to invoke the service every 15 seconds.  
**Roles:** Sales Person receives notification; backend job performs scheduling.  
**Frontend:** Notification display in Sales Person workspace.  
**API:** No direct reminder-management endpoint; worker is `backend.follow_up_reminders`.  
**Tables:** `follow_ups`, `follow_up_status`, `lead_assignments`, `users`, `notification_table`, `crm_timestamp_metadata`.  
**Evidence:** [`deploy/systemd/crm-follow-up-reminders.service`](../deploy/systemd/crm-follow-up-reminders.service), [`deploy/systemd/crm-follow-up-reminders.timer`](../deploy/systemd/crm-follow-up-reminders.timer).  
**Status:** **Fully implemented in source; deployment/runtime activation not verified**.

**Feature:** Assignment reminder delivery.  
**Operations:** Assignment reminder schema and rescheduling helper exist, but `run_assignment_reminders_job()` explicitly logs that automatic assignment reminders are disabled and returns without creating notifications.  
**Roles:** No active recipient flow.  
**Frontend/API:** No active user-facing reminder management flow.  
**Tables:** `lead_assignment_reminders`, `lead_assignments`, `notification_table`.  
**Evidence:** [`backend/assignment_reminders.py`](../backend/assignment_reminders.py), [`backend/reschedule_assignment_reminders.py`](../backend/reschedule_assignment_reminders.py).  
**Status:** **Not implemented as active automatic delivery** (supporting schema/helper code exists).

### Sales, payments, products, and social post registry

**Feature:** Sales and sales pipeline.  
**Operations:** Admin lists sales; creates sales with generated invoice IDs; edits sale/product/lead, amount, paid/due/tax/discount, status, payment method, and description; views sales pipeline counts and select options.  
**Roles:** Admin only.  
**Frontend:** [`frontend/app/admin/sales/page.tsx`](../frontend/app/admin/sales/page.tsx).  
**API:** `GET/POST /admin/sales`; `GET /admin/sales/pipeline`; `GET /admin/sales/options`; `PATCH /admin/sales/{sale_id}`.  
**Tables:** `sales`, `products`, `leads`, `users`, `sale_status`, `payment_status`, `market_sources`, `crm_timestamp_metadata`; sale status changes also queue AI score refresh events.  
**Status:** **Fully implemented** for the operations above; no sale-delete endpoint was found.

**Feature:** Payments view.  
**Operations:** Displays and locally filters sale records by text, payment status/method, and dates; derives record/paid/due/settled summary values from the sales response.  
**Roles:** Admin.  
**Frontend:** [`frontend/app/admin/payments/page.tsx`](../frontend/app/admin/payments/page.tsx).  
**API:** Reuses `GET /admin/sales` and `GET /admin/sales/options`; no separate payments API was found.  
**Tables:** Same sales and lookup tables as Sales.  
**Status:** **Partially implemented** as a view over sales. A dedicated payment create/update/reconciliation workflow is not evidenced.

**Feature:** Product and category catalog.  
**Operations:** List/read/create/update/delete products; retrieve active category lookup options; upload and serve product images; store product description, prices, tax, discounts, and vehicle details used by the CRM and social publishing.  
**Roles:** Admin only.  
**Frontend:** [`frontend/app/admin/products/page.tsx`](../frontend/app/admin/products/page.tsx).  
**API:** `/admin/products` (`GET/POST`), `/admin/products/{product_id}` (`GET/PUT/DELETE`), `/admin/products/images/{filename}` (`GET`), `/admin/product-categories` (`GET active categories`). No category create/update/delete endpoints were found.  
**Tables:** `products`, `product_categories`, `social_media_posts`, `social_accounts`.  
**Status:** **Fully implemented** for catalog operations; publishing requires the relevant Meta integration.

**Feature:** Social-media post registry.  
**Operations:** Create/list/read/update/delete CRM records associating a product with an external Facebook, Instagram, or YouTube post ID, URL, title, and status. This registry is separate from direct publishing.  
**Roles:** Admin.  
**Frontend:** [`frontend/app/admin/social-media-posts/page.tsx`](../frontend/app/admin/social-media-posts/page.tsx).  
**API:** `GET/POST /admin/social-media-posts`; `GET/PUT/DELETE /admin/social-media-posts/{social_post_id}`.  
**Tables:** `social_media_posts`, `products`.  
**Status:** **Fully implemented** for registry CRUD. YouTube is only represented as a supported registry platform; no YouTube API integration was found.

### Email

**Feature:** CRM lead email and delivery history.  
**Operations:** List valid email-bearing leads visible to the user; send one private-to-recipient message per selected lead; show provider readiness; persist sent/failed results and view paginated history. Sales Person access is limited to own leads and own history; Admin can see all email-bearing leads/history.  
**Roles:** Admin and Sales Person.  
**Frontend:** Admin [`frontend/app/admin/email/page.tsx`](../frontend/app/admin/email/page.tsx), Sales Person [`frontend/app/sales-person/email/page.tsx`](../frontend/app/sales-person/email/page.tsx), shared [`frontend/app/components/EmailModule.tsx`](../frontend/app/components/EmailModule.tsx).  
**API:** `GET /email/leads`, `GET /email/status`, `POST /email/send`, `GET /email/history`.  
**Tables:** `email_history`, `users`, `leads`, `lead_assignments`, `crm_timestamp_metadata`.  
**Integration:** SMTP over TLS/SSL with optional username/password authentication; backend environment must define host and sender address and, if authenticated, both username and password. Credentials are not returned by the API.  
**Status:** **Requires external configuration**. Without valid SMTP settings, status reports not configured and send attempts are recorded as failed rather than delivered.

### WhatsApp

**Feature:** WhatsApp lead conversations and manual outbound messaging.  
**Operations:** Sales Persons can view lead message history, list WhatsApp conversations and the current message window, fetch available templates, send text replies or approved templates, and reconcile uncertain send outcomes. Messages are matched to leads using canonical phone identity and stored with provider event/signature metadata.  
**Roles:** Sales Person for their assigned leads; Admin has separate operational and connection-management paths.  
**Frontend:** [`frontend/app/sales-person/messages/page.tsx`](../frontend/app/sales-person/messages/page.tsx), [`frontend/app/sales-person/leads/[id]/page.tsx`](../frontend/app/sales-person/leads/%5Bid%5D/page.tsx), [`frontend/app/components/WhatsAppConsentRequest.tsx`](../frontend/app/components/WhatsAppConsentRequest.tsx), Admin import [`frontend/app/admin/whatsapp-import/page.tsx`](../frontend/app/admin/whatsapp-import/page.tsx).  
**API:** `GET /staff/sales-person/leads/{lead_id}/messages`; `GET /staff/sales-person/leads/{lead_id}/whatsapp-conversations`; `GET /staff/sales-person/leads/{lead_id}/message-window`; `GET /staff/sales-person/leads/{lead_id}/whatsapp-templates`; `POST /staff/sales-person/leads/{lead_id}/messages`; `POST /staff/sales-person/leads/{lead_id}/messages/template`. Admin import is `POST /admin/whatsapp/import`. Provider webhooks are `GET/POST /webhooks/whatsapp`; the legacy `/webhook` endpoint also forwards WhatsApp payloads.  
**Tables:** `lead_messages`, `whatsapp_processed_messages`, `whatsapp_manual_send_attempts`, `whatsapp_connections`, `leads`, `lead_assignments`, `users`, `crm_timestamp_metadata`.  
**Integration:** Meta WhatsApp Cloud API and Graph API. Webhook verification and SHA-256 signature validation are implemented; connection tokens are stored encrypted. Provider account, app secret, phone-number registration, webhook configuration, and API version are required.  
**Status:** **Requires external configuration** for live delivery/webhook operation; messaging, validation, durable send-attempt, and reconciliation code is present.

**Feature:** WhatsApp connection setup and coexistence.  
**Operations:** Admin can inspect connections and legacy connection state, register/import an existing connection, configure Meta Embedded Signup, subscribe a connection to webhook fields, request/confirm coexistence history/contact synchronization, and view connection status. Feature readiness is conditional on explicit flags and provider credentials.  
**Roles:** Admin only.  
**Frontend:** Integration navigation exists in [`frontend/app/admin/settings/integrations/page.tsx`](../frontend/app/admin/settings/integrations/page.tsx), which redirects to Instagram; no dedicated WhatsApp settings screen was found.  
**API:** `GET /admin/settings/integrations/whatsapp/connections`; `GET /admin/settings/integrations/whatsapp/connections/{connection_id}`; `GET /admin/settings/integrations/whatsapp/legacy`; `POST /admin/settings/integrations/whatsapp/connections/register-dashboard`; `POST /admin/settings/integrations/whatsapp/connections/import-legacy`; `GET /admin/settings/integrations/whatsapp/embedded-signup/config`; `POST /admin/settings/integrations/whatsapp/embedded-signup/complete`; `POST /admin/settings/integrations/whatsapp/connections/{connection_id}/subscribe`; `GET/POST /admin/settings/integrations/whatsapp/connections/{connection_id}/coexistence-sync`.  
**Tables:** `whatsapp_connections`, `whatsapp_connection_sync_requests`, `whatsapp_coexistence_webhook_events`.  
**Status:** **Requires external configuration**; Embedded Signup/coexistence are additionally feature-flagged.

**Feature:** WhatsApp consent campaigns and opt-out controls.  
**Operations:** Admin creates campaigns, records identity/material reviews, approves campaign text, and reviews consent evidence. Staff can request consent for an eligible lead; a token-based customer page previews and records accept/decline decisions; staff can record written opt-in or revocation evidence. Inbound opt-out phrases and customer “not interested” replies can suppress follow-up.  
**Roles:** Admin for campaign administration; Sales Person/Admin staff endpoints subject to their scoped checks; customer uses the token flow without a CRM login.  
**Frontend:** [`frontend/app/whatsapp-consent/page.tsx`](../frontend/app/whatsapp-consent/page.tsx), [`frontend/app/components/WhatsAppConsentRequest.tsx`](../frontend/app/components/WhatsAppConsentRequest.tsx).  
**API:** `POST /whatsapp-consent/campaigns`; campaign identity/material review and approval routes; `GET /whatsapp-consent/leads/{lead_id}/eligible-campaigns`; `POST /whatsapp-consent/campaigns/{campaign_id}/requests`; `POST /whatsapp-consent/customer/preview`; `POST /whatsapp-consent/customer/decision`; `POST /whatsapp-consent/staff-evidence`; `GET /whatsapp-consent/campaigns/{campaign_key}/status/{lead_id}`.  
**Tables:** `whatsapp_consent_campaigns`, `whatsapp_consent_requests`, `whatsapp_consent_events`, `whatsapp_consent_customer_decisions`, `whatsapp_consent_staff_evidence`, `whatsapp_consent_global_opt_outs`, `whatsapp_customer_followup_suppressions`, plus `leads` and `lead_assignments`.  
**Status:** **Fully implemented** for the consent and evidence workflow; actual message delivery still requires WhatsApp setup.

**Feature:** Automated WhatsApp customer follow-up.  
**Operations:** A message accepted by the provider can start a two-stage follow-up schedule (24 and 48 hours); provider replies, declines/STOP, consent state, newer accepted sends, reassignment, and per-connection settings can suppress/cancel sending. Templates or text are supported, and statuses are reconciled. This is separate from the human follow-up reminder notification.  
**Roles:** Automation sends; Admin configures; Sales Person messaging creates qualifying trigger messages.  
**Frontend:** No dedicated scheduler UI; manual conversation flow is in Sales Person messages.  
**Backend:** [`backend/whatsapp_followups.py`](../backend/whatsapp_followups.py), [`backend/whatsapp_webhook.py`](../backend/whatsapp_webhook.py), [`backend/whatsapp_provider.py`](../backend/whatsapp_provider.py). No direct scheduler-management REST endpoint found.  
**Tables:** `whatsapp_customer_followup_sequences`, `whatsapp_customer_followup_stages`, `whatsapp_customer_followup_suppressions`, `whatsapp_consent_campaigns`, `whatsapp_consent_events`, `whatsapp_consent_global_opt_outs`, `whatsapp_manual_send_attempts`, `whatsapp_processed_messages`, `whatsapp_connections`, `leads`.  
**Status:** **Partially implemented / requires external configuration**. Sending is gated by flags and eligible campaign/template settings; defaults in `backend/config.py` leave key outbound behavior disabled unless explicitly enabled.

### Facebook, Instagram, and Meta Lead Ads

**Feature:** Facebook Page connection, webhook handling, comment replies, and product publishing.  
**Operations:** Admin starts Facebook Login for Business OAuth, views connected Pages, subscribes a Page to feed events, disconnects it, and publishes product/vehicle content to Facebook. The webhook records comment processing state and can reply to comments associated with an active product post.  
**Roles:** Admin configures and publishes; webhook processing is automated.  
**Frontend:** [`frontend/app/admin/settings/integrations/facebook/page.tsx`](../frontend/app/admin/settings/integrations/facebook/page.tsx), product publishing controls in [`frontend/app/admin/products/page.tsx`](../frontend/app/admin/products/page.tsx).  
**API:** `GET /admin/settings/integrations/facebook`; `GET /admin/settings/integrations/facebook/connect`; `POST /admin/settings/integrations/facebook/{social_account_id}/subscribe-feed`; `POST /admin/settings/integrations/facebook/{social_account_id}/disconnect`; callback `GET /integrations/facebook/callback`; product publish `POST /admin/products/{product_id}/publish/facebook`; webhook `GET/POST /facebook/webhook`.  
**Tables:** `social_accounts`, `facebook_oauth_states`, `facebook_processed_comments`, `social_media_posts`, `products`, `crm_timestamp_metadata`.  
**Integration:** OAuth state validation and encrypted tokens; Meta Graph API; webhook verify token and signature; Page permissions, app configuration, and callback URLs required.  
**Status:** **Requires external configuration**; Facebook comment replies also depend on a matching product/post mapping and a working reply generator.

**Feature:** Instagram account connection, media mapping, publishing, and comment replies.  
**Operations:** Admin starts Instagram Business Login OAuth, lists connected accounts and media, maps existing media to a CRM product, subscribes comments, disconnects accounts, and publishes product images/content. Webhooks deduplicate comment events and can reply to product-related comments.  
**Roles:** Admin configures and publishes; webhook processing is automated.  
**Frontend:** [`frontend/app/admin/settings/integrations/instagram/page.tsx`](../frontend/app/admin/settings/integrations/instagram/page.tsx), product controls in [`frontend/app/admin/products/page.tsx`](../frontend/app/admin/products/page.tsx).  
**API:** `GET /admin/settings/integrations/instagram`; `GET /admin/settings/integrations/instagram/connect`; `GET /admin/settings/integrations/instagram/media`; `POST /admin/settings/integrations/instagram/media/{media_id}/map`; `POST /admin/settings/integrations/instagram/{social_account_id}/subscribe-comments`; `POST /admin/settings/integrations/instagram/{social_account_id}/disconnect`; callback `GET /integrations/instagram/callback`; product publish `POST /admin/products/{product_id}/publish/instagram`; webhook `GET/POST /instagram/webhook`.  
**Tables:** `social_accounts`, `instagram_oauth_states`, `instagram_processed_comments`, `social_media_posts`, `products`, `crm_timestamp_metadata`.  
**Integration:** Instagram OAuth and Graph API; encrypted tokens; comment/content publishing permissions and webhook subscriptions required.  
**Status:** **Requires external configuration**.

**Feature:** Meta Lead Ads intake.  
**Operations:** Validates webhook challenge and HMAC signature; fetches lead details from Meta; normalizes form fields; checks duplicate Meta lead IDs and canonical phone matches; inserts new lead and invokes automatic assignment/notification. There is also an older generic `/webhook` route in `test_meta_lead.py`, which handles Meta lead events and delegates WhatsApp payloads.  
**Roles:** No interactive CRM role for webhook intake; Admin manages resulting leads.  
**Frontend:** No dedicated setup/intake page found.  
**API:** Dedicated `GET/POST /meta-leads/webhook`; legacy `GET/POST /webhook`.  
**Tables:** `leads`, `market_sources`, `lead_assignments`, `users`, `notification_table`, `lead_scoring_refresh_queue` and `lead_scoring_snapshots` (through scoring refresh).  
**Integration:** Meta Graph API, configured page/app credentials and webhook signature/verification settings.  
**Status:** **Requires external configuration**.

### Google Business reviews

**Feature:** Google sign-in/business-account connection and review sync.  
**Operations:** OAuth obtains Google Business permissions, stores account tokens, discovers account/location, retrieves and caches reviews, refreshes access token when supported, and lets the reviews UI search/filter/sort displayed reviews and request a sync. A background task is also scheduled after OAuth callback.  
**Roles:** Google OAuth creates or reuses a CRM user and returns the associated CRM token; the review API accepts a `user_id` path parameter. No Admin JWT dependency appears on the review-list/sync endpoints in `backend/routers/google_reviews.py`.  
**Frontend:** Sign-in button on [`frontend/app/page.tsx`](../frontend/app/page.tsx); review screen [`frontend/app/reviews/page.tsx`](../frontend/app/reviews/page.tsx).  
**API:** `GET /api/google/login`; `GET /api/google/callback`; `GET /api/google/reviews/{user_id}`; `POST /api/google/sync-reviews/{user_id}`.  
**Tables:** `google_business_accounts`, `google_reviews`, `users`, `crm_timestamp_metadata`.  
**Integration:** Google OAuth, Google Business Account/Information APIs, and Google Business reviews API; client credentials, redirect URI, and granted API quota required.  
**Status:** **Requires external configuration**; actual Google quota/availability is not established by source. Review sync code catches and suppresses some background failures, so a present route does not guarantee a completed sync.

## 3. Role-based feature lists

### Admin

- Authenticate, manage own profile/password, and use the admin dashboard.
- Create/list/edit/deactivate Business Managers and Sales Persons; assign/unassign Sales Persons to Business Managers.
- Create, search, filter, edit, delete, assign, and reassign leads; inspect details and manage follow-ups.
- Create/manage tasks assigned to Sales Persons; manage products/categories, sales, and social post records.
- View company sales reports and dashboard analytics; view the payments-oriented sales projection.
- Send lead email and view email history (when SMTP is configured).
- Manage Facebook/Instagram integrations and publish products (when configured).
- Manage WhatsApp connection setup, imports, consent campaigns, approvals, and evidence (when configured).
- Submit/inspect lead scoring inputs via backend endpoint; view the resulting score in lead details.

### Business Manager

- Authenticate and use own business-manager dashboard.
- View/search/paginate own assigned Sales Person roster and inspect each person's lead list.
- Create, list, edit, and delete team-scoped tasks.
- No source evidence found for Admin-style Sales Person CRUD, lead assignment/reassignment, lead detail editing, follow-up management, sales, or integration settings.

### Sales Person

- Authenticate and view a personal dashboard.
- View/search/filter assigned leads; edit own lead details and create/edit follow-ups.
- View assigned tasks and update task completion status.
- View/read/unread own notifications.
- View lead messages and WhatsApp conversations/message window/templates; send manual WhatsApp text/template replies when provider setup permits.
- Send email to visible assigned leads and view own sent-email history when SMTP is configured.
- Capture supported lead scoring inputs through the API and view score/classification on lead details.
- No source evidence found for managing other users, products, sales, payment records, team assignments, or integrations.

## 4. AI and automation assessment

### AI lead scoring

- A versioned scoring pipeline is present in `backend/lead_scoring/v1/`; a selected serialized model is loaded from `backend/lead_scoring/v1/artifacts/selected_pipeline.joblib`.
- `backend/lead_scoring/v1/dataset.py` generates a synthetic dataset with at least 5,000 fictional snapshots. `backend/lead_scoring/v1/README.md` explicitly states that training labels and evaluation are synthetic and do **not** establish real-world sales accuracy or calibrated purchase probability.
- The label set is COLD/WARM/HOT and produces a 0–100 score. Scoring snapshots are appended to `lead_scoring_snapshots`.
- Live inputs include lead age only when timestamp metadata establishes the timestamp convention, source channel, manually captured product/enquiry interest, verified inbound WhatsApp activity as an indicator, and manual CRM follow-up information. Live WhatsApp counts, response frequency, response time, and coverage remain unknown/null in the service; unknown histories are not treated as zero.
- Admin and Sales Person endpoints save inputs: `PUT /admin/leads/{lead_id}/scoring-inputs` and `PUT /staff/sales-person/leads/{lead_id}/scoring-inputs`. The frontend displays score/classification on lead detail pages but no scoring-input entry form was found.
- Database triggers queue refreshes on selected lead/input/follow-up/WhatsApp/sale changes. The worker entry point is `python -m backend.lead_scoring.v1.refresh`; `scripts/Register-LeadScoringRefreshTask.ps1` provides a Windows scheduled-task registration helper. The script's presence does not prove a task is registered or running.
- Tables: `lead_scoring_inputs`, `lead_scoring_snapshots`, `lead_scoring_refresh_queue`, `lead_scoring_sale_status_events`, plus source tables `leads`, `sales`, `follow_ups`, `whatsapp_processed_messages`, and `crm_timestamp_metadata`.
- **Status:** **Partially implemented / experimental**. It is wired to live CRM records and displayed in the UI, but the model is trained against synthetic labels and must not be presented as a validated sales-conversion predictor.

### Product reply generation / comment automation

- `backend/ai_service.py` has a verified-facts reply path that answers recognized questions using product facts, or returns an explicit “not listed” response. It also has an Ollama `llama3.2:1b` generation path at `http://localhost:11434/api/generate` when product facts are not supplied.
- Facebook comment handling calls the generator without product facts, so it uses the Ollama path. Instagram comment handling supplies CRM product facts (price, discount, tax, and description), so it uses the verified-facts response logic.
- Facebook and Instagram webhook handlers attempt provider comment replies only for mapped/eligible products and accounts. Webhooks track processing/reply statuses and skip invalid/self-authored/unmapped events.
- This is comment-response automation, not a general CRM chat assistant or autonomous sales workflow. No separate AI configuration page or model-training UI was found.
- **Status:** **Requires external configuration** for Meta webhooks/accounts; Facebook replies additionally require a reachable local Ollama service. Code paths and tests exist, but live provider operation was not exercised.

### Other automation

- New-lead arrival rotation and assignment notification: implemented in `backend/lead_assignment.py`.
- Meta Lead Ads ingestion: webhook-based, signature-verified, deduplicating, and connected to assignment.
- Follow-up notifications: scheduled notification worker and systemd service/timer source exist.
- WhatsApp follow-up sends: delayed 24/48-hour sequence and suppression/consent controls exist, but sending is disabled unless relevant configuration flags and approved campaign/template settings permit it.
- Assignment-reminder worker: explicitly disabled; not an active automation.
- No general workflow builder, scheduled campaign UI, or configurable arbitrary automation engine was found.

## 5. Dashboard and reporting

**Admin dashboard:** `GET /admin/dashboard` supports month/year views and returns summary metrics, pipeline, hot lead, sales trend, source breakdown, conversion, sales by product, payment status, recent sales, and recent leads. UI: [`frontend/app/admin/dashboard/page.tsx`](../frontend/app/admin/dashboard/page.tsx). Tables include `leads`, `sales`, `products`, `market_sources`, `sale_status`, `payment_status`, `users`, and assignment/metadata tables. **Fully implemented**.

**Business Manager dashboard:** `GET /business-manager/dashboard` supplies manager/team-scoped summaries, sales pipeline, team performance, follow-ups, tasks, and recent activities with month/week/year period selection. **Fully implemented**.

**Sales Person dashboard:** `GET /sales-person/dashboard` supplies assigned-lead and sales pipeline information, follow-ups, tasks, and activity for the authenticated Sales Person. **Fully implemented**.

**Company monthly sales report:** `GET /admin/company-reports/monthly-sales?month=…&year=…` returns sales, product, source, sale/payment status, and timestamp data for the requested period. UI: [`frontend/app/admin/company-reports/page.tsx`](../frontend/app/admin/company-reports/page.tsx). **Fully implemented**.

**Report limitation:** These reports are sourced from the current database schema and timestamps. Source presence does not verify production data completeness, business metric definitions, or deployment state.

## 6. Database and relationship inventory

The application uses SQLAlchemy Core table descriptors and raw SQL; `backend/database.py` says its declarative base is reserved for future models, so the existing schema is not represented as a comprehensive ORM relationship model in that file. Relationships below are inferred from declared foreign keys, query joins, and migrations.

| Table group | Tables / purpose |
|---|---|
| Accounts and teams | `users` → `user_types`; `business_manager_assignments` links Business Managers and Sales Persons with active/history timestamps |
| Leads | `leads` (current Sales Person link and source/priority data); `lead_assignments` history; `market_sources`; `priority`; arrival rotation sequence |
| Follow-ups and tasks | `follow_ups` → `leads`, users, follow-up type/status/purpose lookups; `tasks` → `task_types`, priority, assigning user; `notification_table` and `notification_types` |
| Sales and catalog | `sales` → `products`, `leads`, users and sale/payment lookups; `products`; `product_categories` |
| Social integrations | `social_accounts`; `social_media_posts` → products/accounts; `facebook_oauth_states`; `instagram_oauth_states`; `facebook_processed_comments`; `instagram_processed_comments` |
| WhatsApp | `whatsapp_connections`; `whatsapp_processed_messages`; `whatsapp_manual_send_attempts`; `whatsapp_common_auto_replies`; consent campaign/request/event/decision/evidence/global-opt-out tables; customer follow-up sequence/stage/suppression tables; coexistence sync/event tables |
| Email and Google | `email_history` → sender user; `google_business_accounts` → user; `google_reviews` → user |
| AI and time metadata | `lead_scoring_inputs`, `lead_scoring_snapshots`, `lead_scoring_refresh_queue`, `lead_scoring_sale_status_events`; `crm_timestamp_metadata` |

The migration sequence in `backend/alembic/versions/` is the strongest schema-change evidence. It does not confirm that all listed migrations are applied to a live database.

## 7. UI-only, incomplete, and absent capabilities

- **Forgot password:** visible on the login screen, but the button has no behavior or matching recovery API — **Not implemented**.
- **Payments:** dedicated page is a filter/summary view over Admin sales APIs; no independent payment CRUD or reconciliation endpoint — **Partially implemented**.
- **AI scoring inputs:** API exists, score/classification are displayed, but a user-facing scoring-input form was not found — **Backend implemented** for input capture; scoring remains **Partially implemented / experimental**.
- **Business Manager lead details:** managers can list team leads, but a manager-specific lead detail/edit/follow-up API was not found.
- **Assignment reminders:** supporting table and rescheduling utility exist, but the scheduled delivery worker is explicitly disabled — **Not implemented** as active delivery.
- **YouTube integration:** YouTube appears in social post registry's allowed platform list only; no YouTube OAuth/publishing/webhook integration was found.
- **Google reviews:** UI and endpoints exist; credentials, quota, and API availability are environment-dependent. The review routes in the inspected file do not declare CRM JWT dependencies.
- **WhatsApp follow-up outbound:** code exists but is gated by settings/consent/template configuration. Do not equate the scheduler code with active sending in a deployed environment.
- No source evidence found for a generic workflow designer, mobile client, comprehensive payment gateway, or model training/review interface.

## 8. Test and evidence index

Test files present in the repository cover authentication/registration, admin and role dashboards, business-manager and Sales Person tasks, leads and assignment, lead details/follow-ups, sales/products/reports/settings, email, Facebook/Instagram/Meta webhooks, WhatsApp connections/consent/import/messaging/follow-ups, timestamp handling, and AI scoring. Examples include `test_auth.py`, `test_leads.py`, `test_lead_assignment.py`, `test_lead_details.py`, `test_business_manager_dashboard.py`, `test_sales_person_tasks.py`, `test_company_reports.py`, `test_email.py`, `test_whatsapp_webhook.py`, `test_facebook_webhook.py`, `test_instagram_webhook.py`, and `test_lead_scoring_v1.py`.

Tests were not executed as part of this read-only inventory. Some database/integration suites require configured services and could create or alter test records. Test-file presence is therefore not a claim that tests pass or that integrations are live.

Primary source entry points: [`backend/main.py`](../backend/main.py), [`backend/auth.py`](../backend/auth.py), [`backend/database.py`](../backend/database.py), and [`frontend/app/components/AppSidebar.tsx`](../frontend/app/components/AppSidebar.tsx).
