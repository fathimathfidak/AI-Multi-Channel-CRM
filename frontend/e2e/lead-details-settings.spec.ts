import { expect, test, type Page, type Route } from "@playwright/test";

const apiOrigin = "http://127.0.0.1:8001";
const frontendOrigin = "http://127.0.0.1:3187";
const corsHeaders = {
  "access-control-allow-origin": frontendOrigin,
  "access-control-allow-methods": "GET, PATCH, OPTIONS",
  "access-control-allow-headers": "Authorization, Content-Type",
};

const lead = {
  lead_id: 501,
  name: "Jamie Smith",
  company: "Original Company",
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

async function installAdminApi(
  page: Page,
  assignmentFails = false,
  phone: string | null = lead.phone,
) {
  const leadSaves: Record<string, unknown>[] = [];
  const assignmentSaves: Record<string, unknown>[] = [];
  await page.addInitScript(() => {
    window.sessionStorage.setItem("access_token", "synthetic-admin-session");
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
    if (url.pathname === "/admin/leads/501/details" && request.method() === "GET") {
      return route.fulfill({
        headers: corsHeaders,
        json: { lead: { ...lead, phone }, followups: [] },
      });
    }
    if (url.pathname === "/admin/lead-options") {
      return route.fulfill({
        headers: corsHeaders,
        json: {
          market_sources: [{ market_source_id: 5, name: "WhatsApp" }],
          priorities: [{ priority_id: 2, name: "HOT" }],
          sales_persons: [
            { user_id: 22, first_name: "Jamie", last_name: "Smith" },
            { user_id: 23, first_name: "Taylor", last_name: "Lee" },
          ],
        },
      });
    }
    if (url.pathname === "/admin/leads/501/details" && request.method() === "PATCH") {
      leadSaves.push(request.postDataJSON());
      return route.fulfill({ headers: corsHeaders, json: { lead_id: 501 } });
    }
    if (url.pathname === "/admin/leads/501/assignment" && request.method() === "PATCH") {
      assignmentSaves.push(request.postDataJSON());
      return route.fulfill(assignmentFails
        ? { status: 503, headers: corsHeaders, json: { detail: "Assignment service unavailable" } }
        : { headers: corsHeaders, json: { lead_id: 501, salesperson_id: 23 } });
    }
    return route.fulfill({ headers: corsHeaders, json: {} });
  });
  return { leadSaves, assignmentSaves };
}

async function installSalespersonApi(
  page: Page,
  phone: string | null = lead.phone,
) {
  const leadSaves: Record<string, unknown>[] = [];
  const assignmentSaves: Record<string, unknown>[] = [];
  await page.addInitScript(() => {
    window.sessionStorage.setItem("access_token", "synthetic-salesperson-session");
  });
  await page.route(`${apiOrigin}/**`, async (route: Route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (request.method() === "OPTIONS") {
      return route.fulfill({ status: 204, headers: corsHeaders });
    }
    if (url.pathname === "/staff/sales-person/me") {
      return route.fulfill({
        headers: corsHeaders,
        json: { user: { user_id: 22, first_name: "Jamie", user_type_id: 3 } },
      });
    }
    if (url.pathname === "/sales-person/notifications") {
      return route.fulfill({
        headers: corsHeaders,
        json: { notifications: [], unread_count: 0 },
      });
    }
    if (url.pathname === "/staff/sales-person/leads/501/details" && request.method() === "GET") {
      const { assigned_to_salesperson_id: _assignment, assigned_to_name: _name, ...salespersonLead } = lead;
      return route.fulfill({
        headers: corsHeaders,
        json: { lead: { ...salespersonLead, phone }, followups: [] },
      });
    }
    if (url.pathname === "/staff/sales-person/lead-options") {
      return route.fulfill({
        headers: corsHeaders,
        json: {
          market_sources: [{ market_source_id: 5, name: "WhatsApp" }],
          priorities: [{ priority_id: 2, name: "HOT" }],
        },
      });
    }
    if (url.pathname === "/staff/sales-person/leads/501/details" && request.method() === "PATCH") {
      leadSaves.push(request.postDataJSON());
      return route.fulfill({ headers: corsHeaders, json: { lead_id: 501 } });
    }
    if (url.pathname === "/admin/leads/501/assignment") {
      assignmentSaves.push(request.postDataJSON());
      return route.fulfill({ status: 403, headers: corsHeaders });
    }
    return route.fulfill({ headers: corsHeaders, json: {} });
  });
  return { leadSaves, assignmentSaves };
}

test("Admin lead details link a valid phone number to the native dialer", async ({ page }) => {
  await installAdminApi(page);
  await page.goto("/admin/leads/501", { waitUntil: "domcontentloaded" });

  await expect(page.getByRole("link", { name: "Call Jamie Smith" })).toHaveAttribute(
    "href",
    "tel:+15550000001",
  );
});

test("Salesperson lead details link a valid phone number to the native dialer", async ({ page }) => {
  await installSalespersonApi(page);
  await page.goto("/sales-person/leads/501", { waitUntil: "domcontentloaded" });

  await expect(page.getByRole("link", { name: "Call Jamie Smith" })).toHaveAttribute(
    "href",
    "tel:+15550000001",
  );
});

test("Lead details disable the call action for an invalid phone number", async ({ page }) => {
  await installAdminApi(page, false, "555-CALL-NOW");
  await page.goto("/admin/leads/501", { waitUntil: "domcontentloaded" });

  await expect(
    page.getByRole("button", { name: "Call Jamie Smith (unavailable)" }),
  ).toBeDisabled();
});

test("Admin settings save lead and changed assignment together; cancel and unchanged assignment are safe", async ({ page }) => {
  const { leadSaves, assignmentSaves } = await installAdminApi(page);
  await page.goto("/admin/leads/501?tab=settings", { waitUntil: "domcontentloaded" });

  const form = page.locator(".lead-settings-form");
  await expect(form.getByLabel("Reassign Salesperson")).toHaveValue("22");
  await expect(form.getByRole("button")).toHaveText(["Cancel", "Save Changes"]);
  await form.getByLabel("Company").fill("Updated Company");
  await form.getByLabel("Reassign Salesperson").selectOption("23");
  await form.getByRole("button", { name: "Save Changes" }).click();
  await expect(page.getByRole("status")).toHaveText("Changes saved successfully.");
  expect(leadSaves).toHaveLength(1);
  expect(assignmentSaves).toEqual([{ salesperson_id: 23 }]);

  await form.getByLabel("Company").fill("Second Company");
  await form.getByRole("button", { name: "Save Changes" }).click();
  await expect.poll(() => leadSaves).toHaveLength(2);
  expect(assignmentSaves).toHaveLength(1);

  await form.getByLabel("Company").fill("Discarded Company");
  await form.getByRole("button", { name: "Cancel" }).click();
  await expect(form.getByLabel("Company")).toHaveValue("Second Company");
  expect(leadSaves).toHaveLength(2);
  expect(assignmentSaves).toHaveLength(1);
});

test("Admin settings report partial save failure without success state", async ({ page }) => {
  const { leadSaves, assignmentSaves } = await installAdminApi(page, true);
  await page.goto("/admin/leads/501?tab=settings", { waitUntil: "domcontentloaded" });

  const form = page.locator(".lead-settings-form");
  await form.getByLabel("Reassign Salesperson").selectOption("23");
  await form.getByRole("button", { name: "Save Changes" }).click();
  await expect(page.locator(".lead-detail-error")).toContainText(
    "Lead information was saved, but salesperson reassignment failed",
  );
  await expect(page.locator(".lead-detail-success")).toHaveCount(0);
  expect(leadSaves).toHaveLength(1);
  expect(assignmentSaves).toEqual([{ salesperson_id: 23 }]);
});

test("Salesperson settings omit assignment and support save and cancel", async ({ page }) => {
  const { leadSaves, assignmentSaves } = await installSalespersonApi(page);
  await page.goto("/sales-person/leads/501?tab=settings", { waitUntil: "domcontentloaded" });

  const form = page.locator(".lead-settings-form");
  await expect(form.getByLabel("Reassign Salesperson")).toHaveCount(0);
  await expect(form.getByRole("button")).toHaveText(["Cancel", "Save Changes"]);
  await form.getByLabel("Company").fill("Salesperson Edit");
  await form.getByRole("button", { name: "Save Changes" }).click();
  await expect(page.getByRole("status")).toHaveText("Changes saved successfully.");
  expect(leadSaves).toHaveLength(1);
  expect(assignmentSaves).toHaveLength(0);

  await form.getByLabel("Company").fill("Discarded Edit");
  await form.getByRole("button", { name: "Cancel" }).click();
  await expect(form.getByLabel("Company")).toHaveValue("Salesperson Edit");
  expect(leadSaves).toHaveLength(1);
});
