import { expect, test, type Page, type Route } from "@playwright/test";

const apiOrigin = "http://127.0.0.1:8001";
const frontendOrigin = "http://127.0.0.1:3187";
const corsHeaders = {
  "access-control-allow-origin": frontendOrigin,
  "access-control-allow-methods": "GET, POST, PATCH, OPTIONS",
  "access-control-allow-headers": "Authorization, Content-Type",
};

const lead = {
  lead_id: 501,
  name: "Jamie Smith",
  company: "Example Company",
  email: "jamie@example.test",
  phone: "+15550000001",
  created_at: "2026-11-30T12:00:00",
};

async function installApi(page: Page) {
  const creates: Array<Record<string, unknown>> = [];
  const updates: Array<Record<string, unknown>> = [];
  let followup: Record<string, unknown> | null = null;

  await page.addInitScript(() => {
    window.sessionStorage.setItem("access_token", "synthetic-ist-test-session");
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
    if (url.pathname === "/admin/lead-options") {
      return route.fulfill({
        headers: corsHeaders,
        json: { market_sources: [], priorities: [], sales_persons: [] },
      });
    }
    if (url.pathname === "/admin/leads/501/details" && request.method() === "GET") {
      return route.fulfill({
        headers: corsHeaders,
        json: { lead, followups: followup ? [followup] : [] },
      });
    }
    if (url.pathname === "/admin/leads/501/follow-ups" && request.method() === "POST") {
      const changes = request.postDataJSON() as Record<string, unknown>;
      creates.push(changes);
      followup = {
        follow_id: 901,
        ...changes,
        scheduled_at: String(changes.scheduled_at).replace(/Z$/, ""),
        status: "Pending",
        completed: false,
        timestamp_metadata: { scheduled_at: "utc-v1" },
      };
      return route.fulfill({ headers: corsHeaders, json: followup });
    }
    if (
      url.pathname === "/admin/leads/501/follow-ups/901"
      && request.method() === "PATCH"
    ) {
      const changes = request.postDataJSON() as Record<string, unknown>;
      updates.push(changes);
      followup = {
        ...followup!,
        ...changes,
        scheduled_at: typeof changes.scheduled_at === "string"
          ? changes.scheduled_at.replace(/Z$/, "")
          : followup!.scheduled_at,
      };
      return route.fulfill({ headers: corsHeaders, json: followup });
    }
    return route.fulfill({ headers: corsHeaders, json: {} });
  });
  return { creates, updates };
}

for (const timezoneId of ["Asia/Kolkata", "UTC", "America/Los_Angeles"]) {
  test.describe(`Standardized IST datetime in ${timezoneId}`, () => {
    test.use({ timezoneId });

    test("keeps the selected IST time in the list and edit form after saving", async ({ page }) => {
      const { creates, updates } = await installApi(page);
      await page.goto("/admin/leads/501", { waitUntil: "domcontentloaded" });
      await page.getByRole("tab", { name: "Follow-ups" }).click();

      await page.getByRole("button", { name: "Add Follow-up" }).click();
      const createForm = page.locator(".lead-followup-form");
      await createForm.getByLabel("Follow-up Type / Title").fill("IST Timestamp Check");
      await createForm.getByLabel("Scheduled Date and Time").fill("2026-11-30T17:30");
      await createForm.getByRole("button", { name: "Save Follow-up" }).click();

      const expectedDisplay = await page.evaluate(() => new Intl.DateTimeFormat(
        "en-IN",
        {
          dateStyle: "medium",
          timeStyle: "short",
          timeZone: "Asia/Kolkata",
        },
      ).format(new Date("2026-11-30T12:00:00Z")));
      const card = page.locator(".lead-followup-card");
      await expect(card.locator("time")).toHaveText(expectedDisplay);
      expect(creates).toEqual([expect.objectContaining({
        scheduled_at: "2026-11-30T12:00:00.000Z",
      })]);
      await card.getByRole("button", { name: "Edit" }).click();

      const dialog = page.getByRole("dialog", { name: "Edit Follow-up" });
      await expect(dialog.getByLabel("Scheduled Date")).toHaveValue("2026-11-30");
      await expect(dialog.getByLabel("Scheduled Time")).toHaveValue("17:30");
      await dialog.getByRole("button", { name: "Save Changes" }).click();

      await expect(card.locator("time")).toHaveText(expectedDisplay);
      expect(updates).toHaveLength(1);
      expect(updates[0]).not.toHaveProperty("scheduled_at");
    });
  });
}
