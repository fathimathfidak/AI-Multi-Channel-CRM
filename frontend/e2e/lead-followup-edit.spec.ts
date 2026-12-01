import { expect, test, type Page, type Route } from "@playwright/test";

const apiOrigin = "http://127.0.0.1:8001";
const frontendOrigin = "http://127.0.0.1:3187";
const corsHeaders = {
  "access-control-allow-origin": frontendOrigin,
  "access-control-allow-methods": "GET, PATCH, OPTIONS",
  "access-control-allow-headers": "Authorization, Content-Type",
};

test.use({ timezoneId: "Asia/Kolkata" });

const lead = {
  lead_id: 501,
  name: "Jamie Smith",
  company: "Example Company",
  email: "jamie@example.test",
  phone: "+15550000001",
  campaign_id: "campaign-501",
  location: "Bengaluru",
  market_source_id: 5,
  priority_id: 2,
  source: "WhatsApp",
  priority: "HOT",
  created_at: "2026-09-15T12:00:00",
  updated_at: "2026-09-16T12:00:00",
  assigned_to_salesperson_id: 22,
  assigned_to_name: "Jamie Smith",
};

async function installApi(
  page: Page,
  role: "admin" | "sales-person",
  options: { scheduledAt?: string; notificationCreatedAt?: string } = {},
) {
  const updates: Record<string, unknown>[] = [];
  let followup = {
    follow_id: 901,
    title: "Introduction Call",
    status: "Pending",
    scheduled_at: options.scheduledAt ?? "2030-10-12T08:30:00",
    points_to_discuss: "Initial requirements",
    summary_of_discussion: "First contact",
    completed: false,
  };
  await page.addInitScript(() => {
    window.sessionStorage.setItem("access_token", "synthetic-followup-session");
  });
  await page.route(`${apiOrigin}/**`, async (route: Route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (request.method() === "OPTIONS") {
      return route.fulfill({ status: 204, headers: corsHeaders });
    }
    if (url.pathname === "/admin/me") {
      return route.fulfill({
        headers: corsHeaders,
        json: { user: { first_name: "Admin", user_type_id: 1 } },
      });
    }
    if (url.pathname === "/staff/sales-person/me") {
      return route.fulfill({
        headers: corsHeaders,
        json: { user: { user_id: 22, first_name: "Jamie", user_type_id: 3 } },
      });
    }
    if (url.pathname === "/sales-person/notifications") {
      const notifications = options.notificationCreatedAt
        ? [{
          notification_id: 801,
          type: 2,
          lead_id: 501,
          task_id: null,
          follow_up_id: 901,
          title: "Follow-Up Reminder",
          message: "Reminder: You have a follow-up scheduled for this lead.",
          created_at: options.notificationCreatedAt,
          is_read: false,
          read_at: null,
        }]
        : [];
      return route.fulfill({
        headers: corsHeaders,
        json: { notifications, unread_count: notifications.length },
      });
    }
    if (url.pathname === "/admin/lead-options") {
      return route.fulfill({
        headers: corsHeaders,
        json: { market_sources: [], priorities: [], sales_persons: [] },
      });
    }
    if (url.pathname === "/staff/sales-person/lead-options") {
      return route.fulfill({
        headers: corsHeaders,
        json: { market_sources: [], priorities: [] },
      });
    }
    const detailsPath = role === "admin"
      ? "/admin/leads/501/details"
      : "/staff/sales-person/leads/501/details";
    if (url.pathname === detailsPath && request.method() === "GET") {
      const { assigned_to_salesperson_id: _assignment, assigned_to_name: _name, ...salespersonLead } = lead;
      return route.fulfill({
        headers: corsHeaders,
        json: {
          lead: role === "admin" ? lead : salespersonLead,
          followups: [{ ...followup }],
        },
      });
    }
    const updatePath = role === "admin"
      ? "/admin/leads/501/follow-ups/901"
      : "/staff/sales-person/leads/501/follow-ups/901";
    if (url.pathname === updatePath && request.method() === "PATCH") {
      const changes = request.postDataJSON() as Record<string, unknown>;
      updates.push(changes);
      if (changes.title === "Rejected title") {
        return route.fulfill({
          status: 503,
          headers: corsHeaders,
          json: { detail: "Follow-up service unavailable." },
        });
      }
      const scheduledValue = typeof changes.scheduled_at === "string"
        ? changes.scheduled_at.replace(/Z$/, "")
        : followup.scheduled_at;
      const scheduledAt = new Date(`${scheduledValue}Z`);
      const completed = Boolean(changes.completed);
      followup = {
        ...followup,
        ...changes,
        scheduled_at: scheduledValue,
        completed,
        status: completed
          ? "Completed"
          : scheduledAt.getTime() < Date.now()
            ? "Overdue"
            : "Pending",
      };
      return route.fulfill({ headers: corsHeaders, json: { ...followup } });
    }
    return route.fulfill({ headers: corsHeaders, json: {} });
  });
  return { updates };
}

test("Sales Person follow-up list and edit form display UTC-naive time in IST", async ({ page }) => {
  await installApi(page, "sales-person", {
    scheduledAt: "2030-10-12T08:30:00",
  });
  await page.goto("/sales-person/leads/501", { waitUntil: "domcontentloaded" });
  await page.getByRole("tab", { name: "Follow-ups" }).click();

  const card = page.locator(".lead-followup-card");
  const expectedListTime = await page.evaluate(() => new Intl.DateTimeFormat(
    "en-IN",
    { dateStyle: "medium", timeStyle: "short" },
  ).format(new Date("2030-10-12T08:30:00Z")));
  await expect(card.locator("time")).toHaveText(expectedListTime);
  await card.getByRole("button", { name: "Edit" }).click();
  const dialog = page.getByRole("dialog", { name: "Edit Follow-up" });
  await expect(dialog.getByLabel("Scheduled Date")).toHaveValue("2030-10-12");
  await expect(dialog.getByLabel("Scheduled Time")).toHaveValue("14:00");
});

test("IST date rollover is consistent in follow-up list, editor and notification", async ({ page }) => {
  const utcDateTime = "2030-10-12T22:45:00";
  await installApi(page, "sales-person", {
    scheduledAt: utcDateTime,
    notificationCreatedAt: utcDateTime,
  });
  await page.goto("/sales-person/leads/501", { waitUntil: "domcontentloaded" });
  await page.getByRole("tab", { name: "Follow-ups" }).click();

  const expectedListTime = await page.evaluate(() => new Intl.DateTimeFormat(
    "en-IN",
    { dateStyle: "medium", timeStyle: "short" },
  ).format(new Date("2030-10-12T22:45:00Z")));
  const expectedNotificationTime = await page.evaluate(
    () => new Date("2030-10-12T22:45:00Z").toLocaleString(),
  );
  const card = page.locator(".lead-followup-card");
  await expect(card.locator("time")).toHaveText(expectedListTime);
  await card.getByRole("button", { name: "Edit" }).click();
  const dialog = page.getByRole("dialog", { name: "Edit Follow-up" });
  await expect(dialog.getByLabel("Scheduled Date")).toHaveValue("2030-10-13");
  await expect(dialog.getByLabel("Scheduled Time")).toHaveValue("04:15");
  await dialog.getByRole("button", { name: "Cancel" }).click();

  await page.getByRole("button", { name: "Notifications, 1 unread" }).click();
  await expect(page.locator(".staff-notification-panel time")).toHaveText(
    expectedNotificationTime,
  );
});

for (const role of ["admin", "sales-person"] as const) {
  test(`${role} can edit follow-up details, cancel, and retain backend status`, async ({ page }) => {
    const { updates } = await installApi(page, role);
    const browserDialogs: string[] = [];
    page.on("dialog", async (dialog) => {
      browserDialogs.push(dialog.type());
      await dialog.dismiss();
    });
    const path = role === "admin" ? "/admin/leads/501" : "/sales-person/leads/501";
    await page.goto(path, { waitUntil: "domcontentloaded" });
    await page.getByRole("tab", { name: "Follow-ups" }).click();

    const card = page.locator(".lead-followup-card");
    await card.getByRole("button", { name: "Edit" }).click();
    const dialog = page.getByRole("dialog", { name: "Edit Follow-up" });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole("button")).toHaveText(["Cancel", "Save Changes"]);
    await expect(dialog.getByLabel("Follow-up Type / Title")).toHaveValue("Introduction Call");
    await expect(dialog.getByLabel("Points to Discuss")).toHaveValue("Initial requirements");
    await expect(dialog.getByLabel("Summary of Discussion")).toHaveValue("First contact");
    await expect(dialog.getByLabel("Completed")).not.toBeChecked();

    const initialLocalDateTime = await page.evaluate(() => {
      const timestamp = new Date("2030-10-12T08:30:00Z");
      const local = new Date(timestamp.getTime() - timestamp.getTimezoneOffset() * 60_000)
        .toISOString()
        .slice(0, 16);
      return local.split("T");
    });
    await expect(dialog.getByLabel("Scheduled Date")).toHaveValue(initialLocalDateTime[0]);
    await expect(dialog.getByLabel("Scheduled Time")).toHaveValue(initialLocalDateTime[1]);

    await dialog.getByLabel("Follow-up Type / Title").fill("Discarded title");
    await dialog.getByLabel("Points to Discuss").fill("Discarded points");
    await dialog.getByLabel("Completed").check();
    await dialog.getByRole("button", { name: "Cancel" }).click();
    await expect(dialog).toHaveCount(0);
    expect(updates).toHaveLength(0);
    await expect(card.locator("h3")).toHaveText("Introduction Call");

    await card.getByRole("button", { name: "Edit" }).click();
    const edit = page.getByRole("dialog", { name: "Edit Follow-up" });
    await edit.getByLabel("Follow-up Type / Title").fill("Rejected title");
    await edit.getByRole("button", { name: "Save Changes" }).click();
    await expect(edit.getByRole("alert")).toHaveText("Follow-up service unavailable.");
    await expect(edit).toBeVisible();
    expect(updates).toHaveLength(1);

    await edit.getByLabel("Follow-up Type / Title").fill("Updated Introduction Call");
    await edit.getByLabel("Scheduled Date").fill("2030-12-15");
    await edit.getByLabel("Scheduled Time").fill("16:25");
    await edit.getByLabel("Points to Discuss").fill("Updated requirements and budget");
    await edit.getByLabel("Summary of Discussion").fill("Sent proposal");
    await edit.getByLabel("Completed").check();
    const expectedScheduledAt = await page.evaluate(
      () => new Date("2030-12-15T16:25").toISOString(),
    );
    await edit.getByRole("button", { name: "Save Changes" }).click();

    await expect(page.locator(".lead-detail-success")).toHaveText("Follow-up updated successfully.");
    await expect(card.locator("h3")).toHaveText("Updated Introduction Call");
    await expect(card.locator(".lead-followup-status")).toHaveText("Completed");
    expect(updates[1]).toEqual({
      title: "Updated Introduction Call",
      scheduled_at: expectedScheduledAt,
      points_to_discuss: "Updated requirements and budget",
      summary_of_discussion: "Sent proposal",
      completed: true,
    });
    expect(browserDialogs).toEqual([]);

    await page.reload({ waitUntil: "domcontentloaded" });
    await page.getByRole("tab", { name: "Follow-ups" }).click();
    const persistedCard = page.locator(".lead-followup-card");
    await persistedCard.getByRole("button", { name: "Edit" }).click();
    const persisted = page.getByRole("dialog", { name: "Edit Follow-up" });
    await expect(persisted.getByLabel("Follow-up Type / Title")).toHaveValue("Updated Introduction Call");
    await expect(persisted.getByLabel("Scheduled Date")).toHaveValue("2030-12-15");
    await expect(persisted.getByLabel("Scheduled Time")).toHaveValue("16:25");
    await expect(persisted.getByLabel("Points to Discuss")).toHaveValue("Updated requirements and budget");
    await expect(persisted.getByLabel("Summary of Discussion")).toHaveValue("Sent proposal");
    await expect(persisted.getByLabel("Completed")).toBeChecked();

    await persisted.getByLabel("Completed").uncheck();
    await persisted.getByRole("button", { name: "Save Changes" }).click();
    await expect(persistedCard.locator(".lead-followup-status")).toHaveText("Pending");

    await persistedCard.getByRole("button", { name: "Edit" }).click();
    const overdueEdit = page.getByRole("dialog", { name: "Edit Follow-up" });
    await overdueEdit.getByLabel("Scheduled Date").fill("2020-01-01");
    await overdueEdit.getByLabel("Scheduled Time").fill("09:00");
    await overdueEdit.getByRole("button", { name: "Save Changes" }).click();
    await expect(persistedCard.locator(".lead-followup-status")).toHaveText("Overdue");
  });
}
