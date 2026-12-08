# Flutter vs. Next.js CRM Feature-Parity Audit

**Audit date:** 2026-12-03  
**Scope:** Current repository source for the Next.js frontend, Flutter mobile
client, and FastAPI backend. Findings describe source as inspected; they do not
assert that the current deployment has applied every migration or configured
every provider.

## Executive summary

The Flutter app is an authenticated, API-connected CRM client for all three
roles, but it is **not at feature parity** with the Next.js CRM. This source
re-audit also removed Admin navigation entries not present in the web CRM and
closed several verified gaps: lead-list filters and pagination, follow-up
editing/completion, Facebook Page selection during product publishing,
WhatsApp free-text safety gating, and staff status initialization. These are
covered by Flutter tests; no live provider or production service was exercised.

The most important discrepancies are:

1. Admin cannot reassign leads from Flutter. Lead search, supported filters,
   pagination, and follow-up editing/completion are now API-connected, but lead
   deletion, several editable fields, and table actions remain missing.
2. Admin and Business Manager task screens cannot edit or delete tasks and
   mobile task assignment supports only one Sales Person per create action.
3. Admin lead create/edit/delete and reassignment are still incomplete.
   The mobile list now matches the web's search/filter/pagination parameters,
   but lead table actions, all editable fields, and manual reassignment are
   not at parity.
4. The Instagram account screen omits the web workflow for selecting accounts,
   listing/paginating existing media, and mapping media to CRM products.
5. WhatsApp has no mobile-wide assigned-lead inbox; the screen is entered from
   one lead, uses the first available connection, does not collect template
   parameters, and does not implement the customer consent decision page or
   staff evidence/revocation workflow. Free-text is now disabled unless the
   service window is open, verified inbound history exists, and the customer
   has not opted out.
6. The Admin dashboard now reproduces the inspected web Admin dashboard
   sections, API-backed metrics, month/year controls, and responsive charts.
   The Admin implementation has mocked contract/widget coverage but has not
   been verified against a live authenticated CRM. Business Manager and Sales
   Person dashboards still lack web period selectors/charts. The monthly
   company report remains a generic API-record view rather than the web
   report's filterable table and total.
7. There are also backend/web limitations, not just Flutter gaps: category
   CRUD and dedicated payment mutation APIs do not exist; Admin/BM notification inbox
   endpoints do not exist; automatic assignment reminders are explicitly
   disabled; and the legacy Google user-ID review endpoints do not enforce JWT.

**Overall finding:** Feature parity is **partial**. No live database, SMTP,
Meta, WhatsApp, or Google provider was exercised as part of this source audit.

## Classification key

| Classification | Meaning in this audit |
|---|---|
| **Fully Implemented** | Flutter exposes the applicable workflow and uses the matching existing backend contract. Provider/runtime configuration may still be required. |
| **Partially Implemented** | Some mobile UI/API workflow exists, but one or more web operations, fields, roles, filters, data paths, or contract details are missing. |
| **UI only / not functionally connected** | A mobile control/screen is present but does not reach a working backend operation for the stated behavior. No feature in the current matrix is classified this way after the fixes below. |
| **Not Implemented** | A functioning web CRM capability exists but no equivalent mobile flow was found. |
| **Not Applicable** | The inspected Next.js CRM does not provide that feature to the role, or the feature is not a functioning web capability. This is not a Flutter parity defect. |

## Role-by-role feature matrix

| Existing CRM feature | Next.js role(s) | Flutter Admin | Flutter Business Manager | Flutter Sales Person |
|---|---|---|---|---|
| Password sign-in and role-specific session | All | Fully Implemented | Fully Implemented | Fully Implemented |
| Staff registration | Business Manager, Sales Person | Not Applicable | Not Implemented | Not Implemented |
| Role-specific dashboard data and presentation | All | Partially Implemented* | Partially Implemented | Partially Implemented |
| Lead search, filters, and pagination | Admin; assigned Sales Person; BM team lead list | Fully Implemented | Partially Implemented | Fully Implemented |
| Lead list fields and row actions | Admin; assigned Sales Person; BM team lead list | Partially Implemented | Partially Implemented | Partially Implemented |
| Admin lead create/edit/delete and full details | Admin | Partially Implemented | Not Applicable | Not Applicable |
| Assigned lead detail/edit | Assigned Sales Person | Not Applicable | Not Applicable | Partially Implemented |
| Automatic assignment on new lead intake | Shared backend; Admin manages resulting leads; Sales Person receives assignment | Fully Implemented* | Not Applicable | Fully Implemented* |
| Manual lead reassignment | Admin | Not Implemented | Not Applicable | Not Applicable |
| Lead follow-up create/edit/complete | Admin; assigned Sales Person | Fully Implemented | Not Applicable | Fully Implemented |
| Scheduled follow-up reminder notification | Sales Person | Not Applicable | Not Applicable | Partially Implemented |
| Automatic assignment reminder delivery | Backend worker is disabled | Not Applicable | Not Applicable | Not Applicable |
| Admin task list/create/edit/delete | Admin | Partially Implemented | Not Applicable | Not Applicable |
| Team-scoped task list/create/edit/delete | Business Manager | Not Applicable | Partially Implemented | Not Applicable |
| Assigned task list/status | Sales Person | Not Applicable | Not Applicable | Partially Implemented |
| Business Manager/Sales Person administration | Admin | Partially Implemented | Not Applicable | Not Applicable |
| Manager-to-Sales-Person assignments | Admin | Fully Implemented | Not Applicable | Not Applicable |
| Business Manager roster and team lead list | Business Manager | Not Applicable | Partially Implemented | Not Applicable |
| Sales, invoice IDs, and pipeline | Admin | Partially Implemented | Not Applicable | Not Applicable |
| Payments summary/filter view | Admin | Fully Implemented* | Not Applicable | Not Applicable |
| Product catalog and image upload | Admin | Partially Implemented | Not Applicable | Not Applicable |
| Product category selection | Admin | Fully Implemented | Not Applicable | Not Applicable |
| Category create/edit/delete | Not present in web/backend | Not Applicable | Not Applicable | Not Applicable |
| Social-media post registry CRUD | Admin | Fully Implemented | Not Applicable | Not Applicable |
| Facebook account connection/status/subscription | Admin | Partially Implemented | Not Applicable | Not Applicable |
| Facebook product publishing | Admin | Fully Implemented | Not Applicable | Not Applicable |
| Instagram account connection/status/subscription | Admin | Partially Implemented | Not Applicable | Not Applicable |
| Instagram media listing and product mapping | Admin | Not Implemented | Not Applicable | Not Applicable |
| Instagram product publishing | Admin | Partially Implemented | Not Applicable | Not Applicable |
| Facebook/Instagram automatic comment replies | Shared backend webhook automation | Fully Implemented* | Not Applicable | Not Applicable |
| Meta Lead Ads intake | Shared backend webhook automation; Admin reviews leads | Fully Implemented* | Not Applicable | Fully Implemented* |
| Email status, send, and history | Admin, Sales Person | Fully Implemented | Not Applicable | Fully Implemented |
| WhatsApp assigned-lead messaging | Sales Person | Not Applicable | Not Applicable | Partially Implemented |
| Admin WhatsApp import | Admin | Not Implemented | Not Applicable | Not Applicable |
| WhatsApp connection/legacy settings module | No corresponding web module | Not Applicable | Not Applicable | Not Applicable |
| Admin WhatsApp consent-campaign module | No corresponding web module | Not Applicable | Not Applicable | Not Applicable |
| Customer consent accept/decline page | Customer token flow; no CRM role | Not Implemented | Not Implemented | Not Implemented |
| Staff written-consent/revocation evidence | Backend API only; no web UI | Not Applicable | Not Applicable | Not Applicable |
| Google Business review display/sync | Admin | Partially Implemented | Not Applicable | Not Applicable |
| AI lead score display and input capture | Admin, Sales Person | Fully Implemented | Not Applicable | Fully Implemented |
| Monthly company sales report | Admin | Partially Implemented | Not Applicable | Not Applicable |
| Sales Person notification inbox | Sales Person | Not Applicable | Not Applicable | Partially Implemented |
| Admin profile edit | Admin | Partially Implemented | Not Applicable | Not Applicable |
| Admin password change | Admin | Not Implemented | Not Applicable | Not Applicable |
| Forgot password | Web control is inert; no working API recovery flow found | Not Applicable | Not Applicable | Not Applicable |

\* Shared-backend automation/intake is not reimplemented in Flutter. Mobile
shows the same persisted CRM data produced by FastAPI; the result remains
subject to server job and provider configuration. Comment automation has no
web or mobile comment queue/rule-editor UI.

\* Admin dashboard component and mocked API-contract parity are implemented;
live authenticated backend data has not been verified, so end-to-end parity
remains **Partially Implemented**.

## Web table and listing parity

The Next.js tables below were inspected directly. Flutter primarily uses cards
instead of compressed tables; card layouts are acceptable only where all
relevant data and actions remain accessible. Current field omissions are
explicitly called out rather than treated as parity.

| Web page/table and columns | Flutter presentation and current parity |
|---|---|
| Admin dashboard sales: Sale ID, Product, Sales Person, Sale Amount, Payment, Status, Date | Admin dashboard expandable recent-sale cards expose all seven fields; the web/API limit of eight records is preserved. **Fully Implemented***. |
| Admin dashboard leads: Lead ID, Lead Name, Phone, Market Source, Sales Person, Lead Status, Date | Admin dashboard expandable recent-lead cards expose all seven fields; the web/API limit of eight records is preserved. **Fully Implemented***. |
| Admin leads: ID, Name, Contacts, Source, Assigned To, Priority, Messages, Actions | Flutter cards preserve all table fields, message viewing, detail/edit navigation, and Admin delete confirmation. Search, source/priority/date/assignment filters, clear, refresh, and pagination use the existing API. **Fully Implemented***. |
| Admin sales: ID, Product, Cost Price, Lead, Invoice ID, Sale Price, Paid, Due, Tax, Status, Payment, Actions | Flutter cards show invoice ID, product, sale price, payment status, pipeline summary, and edit; cost, lead, paid, due, tax, sale status, payment method, created date, web filters, and web table totals are not all represented. **Partially Implemented**. |
| Admin payments: Invoice ID, Sale ID, Lead / Company, Product, Sale Date, Sale Amount, Paid Amount, Due Amount, Payment Status, Payment Method, Sale Status | Dedicated read-only Flutter ledger uses the Web CRM's existing sales/options APIs, shows all ledger values across compact expandable cards, includes the four summary KPIs, and supports search plus combined payment-status, method, and date filters with clear/reset. **Fully Implemented***. |
| Admin products: Image, Product, Description, Cost Price, Sale Price, Tax, Discount, Status, Actions | Flutter responsive cards and Product Details preserve the image, name, code, category, full description, prices, tax, discount, and status; Add/Edit/Delete and publish actions use the existing APIs. **Fully Implemented*** for the inspected Web module. |
| Admin Business Managers/Sales Persons: USER ID, FIRST NAME, LAST NAME, EMAIL, PHONE, STATUS, ACTIONS | Flutter staff cards show name, email, status, and actions; user ID, separate name fields, and phone are omitted. Editing now preserves the existing status. Search/status/archived filtering and pagination remain missing. **Partially Implemented**. |
| Admin tasks: TASK, ASSIGNED TO, TASK TYPE, PRIORITY, STATUS, CREATED AT, ACTIONS | Flutter cards show title, assignee, type, priority, status, and detail-sheet description; created time and edit/delete actions are missing. **Partially Implemented**. |
| Admin social-post registry: Product, Platform, Post ID, Post Title, Post URL, Status, Actions | Flutter uses API-backed cards and a dedicated CRUD form; full column visibility and list filtering are not equivalent. **Partially Implemented**. |
| Admin company report: Sale ID, Product, Sale Source, Sale Price, Discount, Payment, Sale Date & Time, Sale Status, Payment Status | Flutter renders generic records and has no web-equivalent month/year selection, complete table, or total. **Partially Implemented**. |
| Business Manager dashboard team table: Salesperson, Assigned Leads, Pending, Converted, Follow-ups, Actions | Flutter dashboard cards show only a limited set of generic team activity fields; no equivalent full table or period controls. **Partially Implemented**. |
| Business Manager roster listing: Sales Person identity/contact, lead count, and View leads action | Web provides search (name/email/phone), Active/Inactive filter, clear, and pagination. Flutter can list members/open their lead list but lacks those controls and the complete roster fields. **Partially Implemented**. |
| Business Manager Sales Person Leads: name, company, email, source | Web page is a card listing without search/filter/pagination or row actions. Flutter's team-scoped read-only cards preserve those fields; details and follow-up actions are absent from both web and API. **Fully Implemented*** for the listing; detail/actions **Not Applicable**. |
| Sales Person leads: ID, Name, Contacts, Source, Priority, Messages, Actions | Flutter cards preserve all table data, message viewing, and detail/edit navigation. Search, source/priority/date filters, clear, refresh, and pagination use the existing API. **Fully Implemented***. |
| Other lists (email history, notifications, reviews, WhatsApp messages) | The web uses module-specific cards/streams rather than a single shared table schema. Flutter has API-backed cards for email history, notifications, reviews, and lead-level messages; filters, click-through, account selection, or message-template details remain incomplete as listed below. |

The inspected list pages do not expose user-selectable column sorting. Server
or client default ordering is used. Web filters observed include: Admin lead
search/source/priority/date/assignment; Sales Person lead search/source/
priority/date; Admin sales search/sale status/payment status/payment method;
payments search/payment status/payment method/date range; Business Manager
roster search/status; Sales Person notifications
unread-only; Google review search/rating/sort; and month/year or period
controls on reports/dashboards. Flutter now matches lead-list query filters for
Admin and Sales Person, but not the other listed filter sets unless stated in
the module findings. The inspected Web Products list has no search, filter,
sorting, or pagination controls; categories are only selectable in the form.

## Detailed findings

### 1. Authentication, registration, and permissions

- Flutter sign-in calls `POST /auth/login`, persists the JWT in secure storage,
  restores the session, and calls the role-specific `/admin/me`,
  `/staff/business-manager/me`, or `/staff/sales-person/me` endpoint.
- Flutter recognizes the three backend role IDs and changes the navigation and
  module list by role. Backend authorization remains the actual security
  boundary.
- The web application has registration routes for Business Managers and Sales
  Persons. Flutter has no registration screen. Admin provisioning is not a
  public registration route in the inspected CRM.
- The web Admin settings include change-password; Flutter only edits Admin
  profile details. Neither client has a working forgot-password workflow in
  the inspected source.
- Web login supports Google sign-in. Flutter login is password-only. Google
  Business review access is a separate Admin module in Flutter and is not
  equivalent to Google CRM sign-in.
- Email API authorization explicitly allows Admin and Sales Person and scopes
  Sales Person leads/history to that user. Flutter menus expose email to those
  same roles; Business Manager is not enabled.
- Mobile Admin modules are hidden from non-Admin role menus, and the called
  Admin APIs use Admin dependencies. Business Manager team APIs scope results
  to the manager's own active team. Sales Person lead/task/messaging APIs scope
  operations to their own assignments.
- Google mobile review routes use an Admin dependency and the signed-in Admin's
  user ID. The legacy web `GET/POST /api/google/.../{user_id}` routes remain
  user-ID scoped without JWT dependencies, which is an existing authorization
  inconsistency outside the mobile route.

### 2. Leads, automatic assignment, and follow-ups

The current Next.js Admin and Sales Person listing pages, both detail pages,
the Admin lead API, shared lead filters, role-scoped staff routes, and the
Flutter screens were compared directly. This section supersedes earlier Leads
status notes in this audit.

#### Source-based feature matrix

| Web feature / data | Web behavior and role access | Flutter equivalent | Status / verification |
|---|---|---|---|
| Search | Admin and Sales Person search Name, Phone, Email, or Company; web debounces input by 300 ms. Backend uses case-insensitive `ILIKE`. | Same placeholder/fields, clear icon, 300 ms debounce, API `search` query; filter chips expose the active search. | **Fully Implemented**; mocked debounce/query test passes. |
| Source and priority filters | Both listings provide source and priority dropdowns from lead options. | Mobile filter panel uses backend option lists and sends `market_source_id` and `priority_id`. | **Fully Implemented**; combined-query test passes. |
| Date filters | Both listings provide From date and To date; web constrains the date controls against each other. Backend accepts `from_date` and `to_date`. | Mobile date controls use the same query parameters and reset page to 1 when changed. | **Fully Implemented**; mocked test selects both dates and verifies combined query parameters. |
| Assignment filters | Admin only: All, Assigned, Unassigned, or a specific Sales Person. Sales Person has no assignment filter. | Admin-only controls send `assignment_status` or `salesperson_id`; assignment selection is represented in active-filter chips. | **Fully Implemented**; mocked tests verify Assigned, Unassigned, and salesperson query values. |
| Reset, refresh, pagination | Web Clear filters resets the listing; both listings page at 50 records and expose previous/next state and result counts. Neither web table offers user-selectable sorting. | Reset clears all query state and returns to page 1; refresh reloads current query; pagination preserves active filters and follows response flags. No sorting control is added. | **Fully Implemented**; mocked reset and page-2 query assertions pass. |
| Admin list fields and actions | Columns: ID; Name with Company/Location; Contacts (Phone/Email); Source with Created date; Assigned To including inactive marker; Priority; Messages (view message); row navigation and Actions. | Expandable/mobile cards preserve ID, name, company, location, phone, email, source, priority, assigned salesperson/inactive marker, created date, message view, detail navigation, edit, and Admin delete confirmation. | **Fully Implemented** for inspected displayed data/actions; mocked coverage verifies API filters, not every card action. |
| Sales Person list fields and actions | Columns: ID; Name with Company/Location; Contacts; Source with Created date; Priority; Messages; Actions/detail navigation. Results are restricted to active assignments. | Mobile cards preserve these fields and message/detail actions; request uses the Sales Person-scoped listing route. | **Fully Implemented** by source comparison; Sales Person list filtering/pagination is covered by mocked workflow tests. |
| Admin Add Lead | Name (required, max 200); Company (255); Email (320); Phone (100); read-only source “Manual Lead imports”; Priority; Location (255); Message (10,000). Creation uses the existing backend assignment path. | Form includes all fields, options, validation/error/loading/duplicate-submit handling, cancellation, and sends the existing POST payload. | **Fully Implemented**; mocked required-field validation and complete create payload test passes. |
| Admin edit/settings | Active detail Settings fields: Name, Company, Email, Phone, Campaign ID, Location, Source, Priority, and Reassign Salesperson. Reassignment is a separate API operation. The list page also contains an edit modal implementation whose opener is not wired in the inspected web source. | Settings form loads/saves supported fields; Admin can reassign an active salesperson via the existing assignment endpoint. Message editing is retained from the list record using the existing Admin lead PATCH API. | **Partially Implemented**: implemented settings/reassignment and request payload are mocked-tested. Mobile exposes Message editing where the current active web detail form does not; the web list edit modal itself is not reachable. |
| Sales Person edit/settings | Own active leads only. Settings fields: Name, Company, Email, Phone, Campaign ID, Location, Source, Priority. No assignment/delete control. Backend enforces active ownership. | Role-aware Settings form uses Sales Person-scoped detail/update routes and omits Admin reassignment/delete controls. | **Partially Implemented**: source/route behavior inspected; not verified against a live authenticated account. |
| Admin/Sales Person Summary | Summary fields: Name, Company, Email, Phone, Source, Location, Priority, Created At, Updated At, AI Lead Score, Classification. Admin additionally sees Assigned To. | Summary tab renders these API response values, with Admin-only Assigned To and CRM timestamp formatting. | **Fully Implemented** for returned fields; mocked Admin detail test verifies score/classification and role-gated assignment field. |
| Follow-ups | Admin and Sales Person detail tabs show title, scheduled date/time, status, points to discuss, summary, and completion; authorized users can add, edit, and mark complete. | Follow-ups tab uses role-specific routes; create/edit/completion, scheduling conversion, loading/errors, and existing status/completed response fields are handled. | **Fully Implemented** by source comparison and mocked follow-up workflow test; live backend write not performed. |
| Business Manager team leads | Manager can open a Sales Person's team-scoped lead list. Web cards show name, Company/Email, and Source. No manager-specific detail, edit, assignment, or follow-up API/page exists. | Dedicated read-only team lead view displays only those web-visible fields and does not expose record actions. | Listing **Fully Implemented**; additional detail/actions **Not Applicable** because no web/API counterpart exists. |
| Permissions and APIs | Admin routes require Admin authorization; Sales Person routes scope lead operations to assigned records; manager list is team-scoped. | Uses existing routes: `/admin/leads`, `/admin/lead-options`, `/admin/leads/{id}/details`, `/admin/leads/{id}/assignment`, `/admin/leads/{id}/follow-ups`; `/staff/sales-person/leads` and role-scoped equivalents; `/staff/business-manager/sales-persons/{id}/leads`. No backend or database changes were made. | **Partially Implemented** pending live authenticated role verification; mocked role-specific API/UI tests pass. |

#### Leads tests and outstanding verification

- `flutter test test\\leads_parity_test.dart test\\module_workflows_test.dart`:
  **Passed** (11 tests, mocked HTTP; no live CRM credentials or data used).
- The tests cover Admin search debounce, combined source/priority/assignee
  filters, Assigned/Unassigned and date filters, reset, pagination query
  retention, Add Lead validation and payload, Admin settings/reassignment
  payloads, and Business Manager read-only field visibility. Existing workflow
  tests cover Sales Person listing/pagination and follow-up interactions.
- Full Flutter verification: `flutter analyze` **passed** with no issues;
  `flutter test` **passed** (25 tests); `flutter build web --debug` **passed**.
  The web build printed Flutter's standard WebAssembly dry-run compatibility
  warnings for `flutter_secure_storage_web`; the JavaScript debug build
  completed successfully.
- No live authenticated CRM integration test was performed. Live role
  permissions, real record values, API validation messages, and persistent
  create/update/follow-up effects therefore remain **Partially Implemented /
  unverified**.
- Business Manager lead details/actions remain **Not Applicable** to parity
  unless the web CRM and backend add a manager-scoped detail/action workflow.
- No lead-related backend changes or database migrations were made.
- Backend automatic lead assignment is implemented in shared
  `assign_lead_and_notify`: it rotates active Sales Persons in groups of four,
  writes assignment history, updates the current lead owner, and creates a
  Sales Person notification. Manual lead creation and Meta Lead Ads intake use
  this shared backend path.
- A follow-up reminder worker exists and selects upcoming follow-ups, but
  runtime installation/activation was not verified. Assignment-reminder
  delivery is explicitly disabled in `backend/assignment_reminders.py`.
- Flutter notification rows can be marked read/unread but do not navigate to
  the associated lead/task/follow-up like the web staff shell. There is no
  Admin/BM notification inbox API in the inspected backend.

### 3. Tasks

- Flutter lists tasks for all three roles and supports Admin/BM task creation
  and Sales Person status toggling (including reopening).
- Flutter does not implement Admin or BM task edit/delete despite existing
  `PATCH` and `DELETE` APIs and web edit/delete pages.
- Mobile task creation sends one assignee in `assigned_to`. The web Admin task
  form supports multiple Sales Persons; the Business Manager web task workflow
  supports team-scoped task assignment. Mobile therefore does not reproduce
  those assignment workflows.
- Mobile shows task details in a bottom sheet; the web offers full task edit
  pages and detail routes.
- Backend role dependencies are distinct for Admin, Business Manager, and
  Sales Person. Sales Person task reads/updates remain assigned-task scoped.

### 4. Staff and teams

- Admin Flutter screens call the Admin Business Manager and Sales Person
  list/create/update/delete endpoints and support manager assignment and
  unassignment. The core write APIs are connected.
- Compared with the web, mobile staff lists omit search, status/archived
  filters, and pagination; mobile requests a fixed first page of 50.
- Staff form status now initializes from the selected account. A widget test
  verifies that editing an inactive account retains its inactive value.
- The Business Manager mobile team screen can list team members and open a
  member's lead list. It omits web search/pagination and has no lead details,
  follow-up, or team-management controls (the web role does not have Admin
  staff-management rights either).
- Sales Persons do not have staff/team administration in the web CRM or the
  mobile role menu.

### 5. Sales, invoices, and payments

- Flutter Admin sales connects to `/admin/sales`, `/admin/sales/options`, and
  `/admin/sales/pipeline`. Its compact expandable cards show only invoice ID,
  sale amount, lead, product, and payment status while collapsed. Expanded
  cards show paid/due amounts, date, cost, tax, discount, sale/payment
  statuses, payment method, description, identifiers, creator/source details
  when available, and Edit/Delete actions. Each sale expands independently;
  layout tests cover 320x568, 360x800, and 390x844 phone viewports.
- Web Sales includes search and sale/payment filters; Flutter also supports
  search, combined sale/payment filters, clear/reset, refresh, and the pipeline
  summary.
- There is no backend sale-delete route. The web's Delete sale control only
  removes the row from local React state and says it was removed from the
  current view; it does not persist deletion. Flutter presents the same
  local-only behavior with a confirmation dialog.
- The current source shows invoice IDs generated/stored with sales, but no
  separate invoice PDF/print/email API or mobile invoice-document workflow was
  found.
- Web Payments is a read-only summary/filter view over `/admin/sales` and
  `/admin/sales/options`; there is no dedicated payment CRUD/reconciliation
  API. Flutter has a dedicated `/admin/payments` ledger, distinct from Sales.
  Its expandable cards show invoice, payment status, sale/paid/due amounts,
  lead/company, product, date, method, and sale status without repeating
  collapsed fields. It matches the four Web KPIs and supports search, combined
  payment-status/method/date filters, and clear/reset. Payments remains
  read-only and uses GET requests only. Widget coverage includes independent
  expansion, filtering, KPI values, API loading/empty/error/retry states, and
  320x568, 360x800, and 390x844 viewports.
- Sales/payments are Admin-only in the inspected web UI and backend.

### 6. Products, categories, and social post registry

- Flutter Admin product operations use the existing APIs: list, detail fetch,
  create/update through multipart image upload, delete, active category lookup,
  and Facebook/Instagram publishing.
- Mobile product cards use independent expand/collapse state. Collapsed cards
  show the image when available, product name, prominent selling price, code,
  status, and category. Expanded cards expose the full description, category,
  product identifiers, cost/selling prices, tax, discount, status, details
  navigation, Edit/Delete, and existing Facebook/Instagram publishing actions.
  Add/Edit mirrors Web required fields, status defaults/options, field limits,
  numeric constraints, image types and size, and category behavior (required
  on create; preserve an existing inactive category on edit).
- The inspected Web Products list has no search/filter/sort/pagination or
  separate details action. The `/admin/products` API returns all products in
  descending product-ID order. Categories are form options only; neither
  Next.js nor FastAPI provides category create/update/delete functionality.
- Facebook publishing selects an active Page, confirms the public post, sends
  `social_account_id`, then refreshes and verifies the active Social Media
  Posts mapping. Mocked workflow tests cover the mobile API flow; no live Meta
  publication was attempted.
- Flutter social post registry supports list/create/update/delete using the
  existing Admin API. This is the CRM mapping/registry, distinct from posting
  content to the social platform.
- Web registry supports Facebook, Instagram, and YouTube records. YouTube is
  only a registry value; no YouTube publish integration exists in the inspected
  backend or Flutter.

### 7. Facebook and Instagram

**Facebook**

- Flutter can read account state, request an OAuth URL, open it externally,
  subscribe feed events, and disconnect an account.
- The web Facebook integration has the same general connect/subscribe/
  disconnect actions. The backend callback redirects to the web frontend, not
  a mobile deep link; mobile users must return to the app and refresh the
  account state.
- The web Products screen loads connected Pages, requires an active product
  with an image, sends the selected `social_account_id`, and verifies the
  active social-post mapping after publish. Flutter follows the same contract
  with a mobile Page-selection dialog and confirmation. Actual provider
  publishing remains untested.

**Instagram**

- Flutter supports account state, external OAuth launch, comment-event
  subscription, disconnection, and product publish action.
- The Next.js Instagram screen also selects among accounts, fetches and
  paginates Instagram media, shows existing mappings, and maps/updates media
  to products. Flutter has no calls to the media list or media mapping APIs.
- Backend Instagram publishing selects from configured account state; live
  publishing remains contingent on provider scopes/permissions and a valid
  product image.

**Automatic comment replies**

- Facebook and Instagram webhook handlers receive/verify provider events,
  deduplicate/track statuses, resolve product mappings, generate replies, and
  send replies through Meta. These are shared backend flows and do not depend
  on Flutter running.
- Instagram reply generation can use CRM product facts; Facebook's path uses
  its configured Ollama-backed generation path. Connected accounts,
  permissions, webhook setup, and—where applicable—Ollama availability remain
  provider/runtime dependencies.
- Neither client has a general comment queue, manual approval/reply editor, or
  configurable reply-rule UI. Flutter's static integration text is not a
  comment-management workflow.

### 8. WhatsApp messaging and consent

- Flutter exposes WhatsApp from an individual Sales Person lead detail; it
  loads message history, message-window state, eligible consent campaigns,
  and templates, and sends text/template messages through Sales Person APIs.
- Unlike the web `/sales-person/messages` workspace, mobile has no assigned
  leads/conversations inbox. It selects the first available WhatsApp
  connection rather than allowing connection selection when multiple
  connections are available.
- The mobile template action sends `components: []`. The web UI collects
  template component parameters and builds the actual components payload.
  Templates requiring parameters therefore cannot be reliably sent from
  Flutter.
- Mobile text-input enablement now requires the open service window,
  `has_verified_inbound`, and no global opt-out. A widget test verifies that
  free text is disabled when verified inbound history is absent.
- The consent request action creates a customer URL and offers copy-to-clipboard.
  It does not deliver the link. Flutter has no customer consent preview/
  accept/decline page and no Admin/Sales Person UI for written-opt-in or
  revocation evidence.
- Admin navigation no longer exposes WhatsApp Connections, WhatsApp Legacy
  Status, or WhatsApp Consent Campaigns because no corresponding web modules
  exist. The campaign API endpoints and lead-level consent-request workflow
  remain intact; no backend routes or data were removed.
- Admin WhatsApp import (`POST /admin/whatsapp/import`) has a web page but no
  Flutter workflow.
- Automated 24/48-hour WhatsApp customer follow-up is server-side and gated by
  flags, consent, templates, suppression, and provider state. Flutter has no
  scheduler-management UI; live automatic sending is not implied by the mobile
  message screen.

### 9. Email

- Flutter provides the email status/readiness card, eligible lead list,
  recipient selection, subject/body composition, send, and paginated history
  request. It uses `/email/leads`, `/email/status`, `/email/send`, and
  `/email/history`.
- Backend `_email_user` restricts these routes to Admin and Sales Person;
  Sales Person results are scoped to assigned leads and own history. This
  matches the roles exposed by Flutter.
- Core email workflows are **Fully implemented and API-connected** for those
  roles. Actual delivery depends on SMTP configuration. Without it, backend
  returns recorded failures rather than delivering mail.
- Business Manager email is not available in either the web role matrix or
  backend authorization.

### 10. Google Business Reviews

- Flutter Admin can view stored reviews and invoke sync through the
  Admin-JWT-protected `/api/google/mobile/reviews` and
  `/api/google/mobile/sync-reviews` routes, which use the authenticated
  administrator's account.
- Flutter does not provide the Google OAuth account-connection/sign-in flow
  shown on the web. It also lacks the web review search, rating filter, and
  sorting controls.
- Google OAuth callback behavior returns to the web frontend. Google
  credentials, scopes, account ownership, API quota, and review API access are
  required for sync.
- Legacy web `GET /api/google/reviews/{user_id}` and
  `POST /api/google/sync-reviews/{user_id}` accept user IDs without a CRM JWT
  dependency. Mobile's protected routes avoid that boundary, but this remains
  a web/backend permission mismatch requiring separate remediation.

### 11. AI lead scoring

- Flutter Admin and Sales Person lead details display score/classification and
  offer structured input capture through the role-scoped `PUT` endpoints.
  Sales Person input writes are ownership-checked in FastAPI.
- Business Manager has neither scoring detail access nor a corresponding
  backend scoring-input route.
- The mobile input form covers product interest, enquiry type, price,
  discount, and test-drive interest. It does not provide model training,
  evaluation, calibration, or scoring administration.
- Backend model artifacts and documentation explicitly say labels/data are
  synthetic. The numeric score is not a validated purchase probability. The
  scoring refresh worker's deployment/runtime state is not established by this
  source audit.
- **Mobile/API parity:** Admin and Sales Person score/input interactions are
  fully API-connected. **Business/accuracy qualification:** the feature is
  experimental and must not be presented as a production-validated prediction.

### 12. Dashboards, reports, and notifications

#### Admin Dashboard parity

The Next.js Admin source uses the existing `GET /admin/dashboard` endpoint
with the Admin JWT and `period=month&month=<1-12>&year=<year>` (or the matching
year mode). The backend already supplies all components below; no new API or
backend change was required. Flutter requests the selected month/year, refreshes
on demand and periodically while its Dashboard tab is active, and pauses the
periodic refresh when the tab is inactive.

| Web Admin component | Flutter equivalent and API data | Status / verification |
|---|---|---|
| Eight KPI cards: Total Leads, Total Sales, Total Revenue, Hot Lead (name and completed sales), Paid Amount, Sales Persons Added, Business Managers Added, Products Added | Responsive KPI cards from `/admin/dashboard` summary and `hot_lead`; values use returned payload, currency and counts are formatted, and no demo values are used. | **Fully Implemented**; mocked API/widget tests, live API not verified |
| Five-stage Sales Pipeline (Leads, Draft, Confirmed, Won, Cancelled) | Labeled pipeline with connector and real counts from `sales_pipeline`. | **Fully Implemented**; mocked payload |
| Sales & Revenue Trend chart | Responsive, tappable revenue line/area chart, with period labels, currency axis and point inspection from `sales_trend`. | **Fully Implemented**; mocked payload, no live chart data verification |
| Leads by Source donut, legend and counts | Selectable donut and accessible legend from `leads_by_source`; colors follow the web palette. | **Fully Implemented**; mocked payload |
| Lead Conversion donut and legend | Selectable donut from `lead_conversion`; preserves the web source's third-segment calculation (`total_leads - assigned_leads`) even though that legend entry is labeled “Total” and displays total leads. | **Fully Implemented***; mocked payload; web's existing label/value inconsistency is mirrored |
| Sales by Product top-10 bar chart | Responsive horizontal revenue bars, product labels, counts and amounts from `sales_by_product`; same top-10 data and ranking, adapted from the web chart orientation for phone width. | **Fully Implemented**; mocked payload |
| Payment Status donut and legend | Selectable donut and counts from `payment_status`, with status colors/labels and currency totals. | **Fully Implemented**; mocked payload |
| Recent Sales table: Sale ID, Product, Sales Person, Sale Amount, Payment, Status, Date | Expandable cards preserve all seven fields and the API's recent-eight record limit. | **Fully Implemented**; mocked payload and field-visibility test |
| Recent Leads table: Lead ID, Lead Name, Phone, Market Source, Sales Person, Lead Status, Date | Expandable cards preserve all seven fields and the API's recent-eight record limit. | **Fully Implemented**; mocked payload and field-visibility test |
| Month/year controls, loading/empty/error states, refresh and periodic refresh | Month/year selectors request the corresponding API period; retry/refresh reloads; polling is active only on the selected Dashboard tab. Empty, initial error and loading states are handled. | **Fully Implemented**; mocked widget tests |
| Follow-up/task-statistic widgets or other Admin dashboard sections | None are rendered by the inspected Next.js Admin Dashboard. Outstanding amount is returned by the API but not displayed by the web dashboard. | **Not Applicable**; no mobile-only widgets/data invented |

`*` The Flutter dashboard mirrors the web conversion donut's source
inconsistency rather than changing the web-defined behavior. Although
component/data-shape parity is implemented, overall Admin dashboard status
remains **Partially Implemented** until live authenticated backend data is
verified. The six dashboard widget tests use mocked responses. Responsive
widget tests cover 320px and 600px widths; no physical device test was run.

**Validation:** `flutter analyze` passed with no issues; the full `flutter
test` suite passed (20 tests); `flutter build web --debug` succeeded. The web
build printed existing WebAssembly dry-run compatibility warnings from
`flutter_secure_storage_web` (`dart:html`, `dart:js_util`, and `package:js`);
these did not fail the requested debug build. No live Admin login/API session
or production/provider data was tested.

#### Other dashboards, reports, and notifications

- Business Manager and Sales Person dashboards call their matching
  role-scoped backend route, but remain generic summary/record presentations
  rather than the web dashboards' charts, full tables, period controls, and
  drill-down interactions. Flutter uses fixed `period=this_month` for these
  roles while the web provides period selectors.
- Admin Company Reports now supports monthly and yearly periods in both Web
  and Flutter. Monthly Web data retains its nine-column sale table and paid
  total; Flutter uses compact expandable sale cards that expose all nine
  values. Yearly Web/mobile reports share the admin-only
  `/admin/company-reports/yearly-sales` aggregation, annual status/payment
  metrics, and twelve-month breakdown. Revenue follows the existing dashboard
  definition (sum of sale prices across all statuses); completed and cancelled
  counts are shown separately. Mobile report loading, empty, retry/error, and
  expandable states are covered by tests. Live database results were not
  verified.
- Flutter Sales Person notifications support list, unread-only filter, and
  read/unread updates. The web shell additionally navigates from notification
  items to a task, lead messages, or leads. Mobile does not.
- The backend notification inbox is Sales Person-only. Admin and Business
  Manager inbox screens would require backend endpoints if they are intended
  CRM features; neither Next.js nor Flutter currently exposes them.
- Follow-up notifications are generated by a separate scheduled backend job.
  Its source is present, but deployment activation was not checked. Assignment
  reminder delivery is explicitly disabled.

## Missing APIs and contract/permission findings

| Finding | Current source behavior | Audit impact |
|---|---|---|
| Product category writes | Only active category listing is exposed; no category create/update/delete route | No client can provide full category administration |
| Dedicated payment APIs | Web and Flutter payment ledgers reuse sales/options endpoints; no payment write/reconciliation API exists | Read-only payment workflows are supported; payment mutations are not available in either client |
| Sale deletion | Sales API has GET/POST/PATCH only; Next.js delete control updates local state only | Not a persistent backend operation; not a mobile parity requirement |
| Admin/BM notification inbox | Sales Person notification APIs only | Missing inbox would require new backend scope and role policy |
| Business Manager lead details/follow-ups | Team lead-list endpoint exists; no manager-scoped details/follow-up API found | Flutter cannot implement those workflows without backend support |
| Follow-up completion/edit | Admin and Sales Person PATCH routes exist | Now implemented with editable fields and completion state in Flutter |
| Facebook publish account selection | Backend expects/validates selected Page when connected; web and Flutter send `social_account_id` | Request contract now matches; live provider result and mapping refresh remain unverified |
| Instagram media mapping | Backend APIs and web UI support account media listing/mapping; no corresponding Flutter calls | Existing Instagram admin workflow is missing in Flutter |
| WhatsApp template components | Backend expects template components; web builds parameter values; Flutter sends an empty list | Parameterized template sends are incomplete |
| WhatsApp consent app coverage | Customer preview/decision and staff evidence APIs exist; mobile only creates/copies a consent link | Customer and evidence workflows are missing in Flutter |
| Google legacy review authorization | User-ID routes lack JWT dependency; mobile has separate Admin-protected routes | Mobile is scoped; existing web endpoint remains an authorization gap |
| OAuth app return | Meta and Google OAuth callbacks redirect to web frontend | No mobile-specific callback/deep-link UX |
| Assignment reminders | Worker returns immediately with “disabled” log | Existing CRM automation is inactive, not a Flutter-only gap |

## Prioritized remaining work

### P0 — Complete core role workflows and existing web modules

1. **Verify Leads with live authenticated accounts.** Mocked tests cover the
   request contracts and role-specific UI, but real Admin, Business Manager,
   and Sales Person authorization, persistence, and CRM data have not been
   exercised. Business Manager detail/actions remain unavailable in the
   existing web/API implementation.
2. **Complete WhatsApp send and consent workflows.** Add template
   parameter/component editing and connection selection; provide a
   mobile-friendly customer consent URL flow (or explicit external handoff)
   and Admin written-consent/revocation evidence UI. Preserve opt-out,
   ownership, and campaign-approval checks; do not imply that creating or
   copying a URL delivered consent.
3. **Implement Admin WhatsApp import** matching the existing web page and
   `POST /admin/whatsapp/import`; do not invent a separate import API.
4. **Complete Instagram product/media mapping.** Add account selection,
   paginated media listing, mapping updates, and refresh/confirmation feedback.

### P1 — Close remaining role-based workflow gaps

5. Add task edit/delete for Admin and Business Manager, and support the web
   multi-assignee workflow with server-approved team scoping.
6. Add web-equivalent period controls and remaining chart/table/drill-down
   behavior to Business Manager and Sales Person dashboards using existing
   APIs. Admin dashboard and Company Reports components are implemented, but
   live data verification remains outstanding.
7. Add Sales Person notification click-through to task/lead destinations.
8. Add Google review OAuth connection flow or make the web-linked-account
   requirement explicit before mobile review sync.
9. Add Admin password change parity. Keep password recovery out of the
    parity checklist until the web/API flow itself is implemented.
10. Add staff list search/status/archived filters and pagination; add
    Business Manager roster search/status filters and pagination.

### P2 — Resolve system-level gaps and operational readiness

11. Decide whether category CRUD/payment mutation APIs, Admin/BM notification
    inboxes, and Business Manager lead details are required product features.
    If yes, design authorized FastAPI contracts first; they are not current
    functioning web/backend capabilities.
13. Add deliberate mobile OAuth return/deep-link handling for Meta and Google,
    or validate/document the external-browser return/refresh experience.
14. Resolve the legacy Google user-ID endpoint authorization gap without
    breaking the existing web client; keep mobile routes Admin-JWT scoped.
15. Run live integration tests with a non-production CRM database and
    explicitly configured SMTP/Meta/WhatsApp/Google test accounts.
16. Build Android with a JDK/Android SDK and iOS on macOS/Xcode, then exercise
    device-specific secure storage, image picker, external OAuth, and deep-link
    behavior.

## Validation and platform limitations

- `flutter analyze`: passed with no issues.
- `flutter test`: passed, 14 tests. Coverage includes Admin login/token/role
  handling and the newly changed lead, follow-up, staff, Facebook publishing,
  navigation, and WhatsApp-gating workflows. API calls in these tests are
  mocked; this does not verify a live FastAPI deployment or provider account.
- `flutter build web --debug`: passed. Flutter reported that the secure-storage
  web dependency uses `dart:html`/`dart:js_util`, which are not WebAssembly
  compatible; the regular JavaScript web build completed successfully.
- Android build was not run: `flutter doctor --verbose` reports the Android
  SDK command-line tools are missing. iOS build/testing is unavailable on this
  Windows host and requires macOS with Xcode.
- No live database rows or provider APIs were accessed. No backend code or
  tests were changed/run in this parity segment.

## Source evidence reviewed

### Next.js frontend

- Authentication and registration: [login](../../frontend/app/page.tsx),
  [staff login](../../frontend/app/staff-login/page.tsx),
  [registration](../../frontend/app/register/page.tsx).
- Admin leads/details, dashboards, sales, payments, products, tasks, staff,
  email, reports, settings, and social-post pages:
  [frontend/app/admin](../../frontend/app/admin).
- Company Reports API and Web coverage:
  [company_reports.py](../../backend/company_reports.py),
  [Company Reports page](../../frontend/app/admin/company-reports/page.tsx),
  [Company Reports E2E tests](../../frontend/e2e/admin-company-reports-table.spec.ts).
- Business Manager and Sales Person workspaces:
  [frontend/app/business-manager](../../frontend/app/business-manager),
  [frontend/app/sales-person](../../frontend/app/sales-person).
- WhatsApp messaging and public consent:
  [Sales Person messages](../../frontend/app/sales-person/messages/page.tsx),
  [customer consent page](../../frontend/app/whatsapp-consent/page.tsx),
  [WhatsApp import](../../frontend/app/admin/whatsapp-import/page.tsx).
- Social and review pages:
  [Facebook settings](../../frontend/app/admin/settings/integrations/facebook/page.tsx),
  [Instagram settings](../../frontend/app/admin/settings/integrations/instagram/page.tsx),
  [Google reviews](../../frontend/app/reviews/page.tsx).

### Flutter mobile

- Session, login, and shell: [main.dart](../lib/main.dart),
  [api.dart](../lib/api.dart).
- Core role dashboards, leads, follow-ups, tasks, team, and module routing:
  [crm_screens.dart](../lib/crm_screens.dart).
- Company Reports routing:
  [module_workflows.dart](../lib/module_workflows.dart),
  [Flutter report workflow tests](../test/module_workflows_test.dart).
- Sales, product, staff, email, notification, WhatsApp, consent, social,
  integration, Google review, and profile workflows:
  [module_workflows.dart](../lib/module_workflows.dart).
- Existing status notes: [mobile README](../README.md).

### FastAPI/backend

- Route registration and auth/role dependencies:
  [main.py](../../backend/main.py), [auth.py](../../backend/auth.py).
- Leads, automatic assignment, follow-ups, and reminders:
  [leads.py](../../backend/leads.py),
  [lead_assignment.py](../../backend/lead_assignment.py),
  [lead_details.py](../../backend/lead_details.py),
  [follow_up_reminders.py](../../backend/follow_up_reminders.py),
  [assignment_reminders.py](../../backend/assignment_reminders.py).
- Tasks, teams, sales, products, and email:
  [tasks.py](../../backend/tasks.py),
  [business_manager_tasks.py](../../backend/business_manager_tasks.py),
  [sales_person_tasks.py](../../backend/sales_person_tasks.py),
  [staff.py](../../backend/staff.py),
  [sales.py](../../backend/sales.py),
  [products.py](../../backend/products.py),
  [email.py](../../backend/email.py).
- WhatsApp and social integrations:
  [whatsapp_consent.py](../../backend/whatsapp_consent.py),
  [whatsapp_connections.py](../../backend/whatsapp_connections.py),
  [whatsapp_followups.py](../../backend/whatsapp_followups.py),
  [facebook integration](../../backend/facebook_integration.py),
  [Facebook webhook](../../backend/facebook_webhook.py),
  [Instagram integration](../../backend/instagram_integration.py),
  [Instagram webhook](../../backend/instagram_webhook.py),
  [social_media_posts.py](../../backend/social_media_posts.py).
- Google reviews and AI scoring:
  [google_reviews.py](../../backend/routers/google_reviews.py),
  [scoring router](../../backend/lead_scoring/v1/router.py),
  [scoring service](../../backend/lead_scoring/v1/service.py),
  [scoring limitations](../../backend/lead_scoring/v1/README.md).

**Audit limitations:** Feature comparisons are based on current source. No
database rows were read or changed, no migration was created/run, and no live
provider API was called. Flutter validation above uses local tests/builds and
mock API contracts, not an end-to-end CRM deployment.
