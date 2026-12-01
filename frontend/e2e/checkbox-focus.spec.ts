import { expect, test, type Locator, type Page, type Route } from "@playwright/test";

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

const followup = {
  follow_id: 901,
  title: "Introduction Call",
  status: "Scheduled",
  scheduled_at: "2026-09-20T12:00:00",
  points_to_discuss: "Project requirements",
  summary_of_discussion: "",
  completed: false,
};

async function installDetailsApi(page: Page, role: "admin" | "sales-person") {
  const updates: Record<string, unknown>[] = [];
  await page.addInitScript(() => {
    window.sessionStorage.setItem("access_token", "synthetic-checkbox-session");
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
      return route.fulfill({
        headers: corsHeaders,
        json: { notifications: [], unread_count: 0 },
      });
    }
    if (url.pathname === "/admin/lead-options") {
      return route.fulfill({
        headers: corsHeaders,
        json: {
          market_sources: [{ market_source_id: 5, name: "WhatsApp" }],
          priorities: [{ priority_id: 2, name: "HOT" }],
          sales_persons: [{ user_id: 22, first_name: "Jamie", last_name: "Smith" }],
        },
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
    const detailsPath = role === "admin"
      ? "/admin/leads/501/details"
      : "/staff/sales-person/leads/501/details";
    if (url.pathname === detailsPath && request.method() === "GET") {
      const { assigned_to_salesperson_id: _assignment, assigned_to_name: _name, ...salespersonLead } = lead;
      return route.fulfill({
        headers: corsHeaders,
        json: {
          lead: role === "admin" ? lead : salespersonLead,
          followups: [followup],
        },
      });
    }
    const followupPath = role === "admin"
      ? "/admin/leads/501/follow-ups/901"
      : "/staff/sales-person/leads/501/follow-ups/901";
    if (url.pathname === followupPath && request.method() === "PATCH") {
      const changes = request.postDataJSON() as Record<string, unknown>;
      updates.push(changes);
      return route.fulfill({
        headers: corsHeaders,
        json: { ...followup, ...changes, status: changes.completed ? "Completed" : "Scheduled" },
      });
    }
    return route.fulfill({ headers: corsHeaders, json: {} });
  });
  return updates;
}

async function installEmailApi(page: Page, role: "admin" | "sales-person") {
  await page.addInitScript(() => {
    window.sessionStorage.setItem("access_token", "synthetic-checkbox-session");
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
      return route.fulfill({
        headers: corsHeaders,
        json: { notifications: [], unread_count: 0 },
      });
    }
    if (url.pathname === "/email/leads") {
      return route.fulfill({
        headers: corsHeaders,
        json: { leads: [{ lead_id: 501, name: "Jamie Smith", email: "jamie@example.test" }] },
      });
    }
    if (url.pathname === "/email/status") {
      return route.fulfill({
        headers: corsHeaders,
        json: { configured: true, message: "" },
      });
    }
    if (url.pathname === "/email/history") {
      return route.fulfill({
        headers: corsHeaders,
        json: { history: [], current_page: 1, total_pages: 1 },
      });
    }
    return route.fulfill({ headers: corsHeaders, json: {} });
  });
  return role === "admin" ? "/admin/email" : "/sales-person/email";
}

async function expectNormalCheckboxStyle(checkbox: Locator) {
  const styles = await checkbox.evaluate((element) => {
    const computed = window.getComputedStyle(element);
    return {
      boxShadow: computed.boxShadow,
      padding: computed.padding,
      width: computed.width,
      height: computed.height,
    };
  });
  expect(styles).toEqual({
    boxShadow: "none",
    padding: "0px",
    width: "16px",
    height: "16px",
  });
}

async function expectNoWrapperHighlight(wrapper: Locator) {
  const styles = await wrapper.evaluate((element) => {
    const computed = window.getComputedStyle(element);
    return {
      backgroundColor: computed.backgroundColor,
      boxShadow: computed.boxShadow,
      outlineStyle: computed.outlineStyle,
    };
  });
  expect(styles).toEqual({
    backgroundColor: "rgba(0, 0, 0, 0)",
    boxShadow: "none",
    outlineStyle: "none",
  });
}

for (const role of ["admin", "sales-person"] as const) {
  test(`${role} follow-up completion checkbox stays native and keyboard-operable`, async ({ page }) => {
    const updates = await installDetailsApi(page, role);
    const path = role === "admin" ? "/admin/leads/501" : "/sales-person/leads/501";
    await page.goto(path, { waitUntil: "domcontentloaded" });
    await page.getByRole("tab", { name: "Follow-ups" }).click();

    const checkbox = page.getByRole("checkbox", { name: "Completed" });
    await expect(checkbox).toBeVisible();
    await expectNormalCheckboxStyle(checkbox);
    await expectNoWrapperHighlight(page.locator(".lead-complete-check"));
    await checkbox.click();
    await expect(checkbox).toBeChecked();
    await expect.poll(() => updates).toEqual([{ completed: true }]);
    await expectNormalCheckboxStyle(checkbox);
    await expectNoWrapperHighlight(page.locator(".lead-complete-check"));

    await checkbox.press("Space");
    await expect(checkbox).not.toBeChecked();
    await expect.poll(() => updates).toEqual([{ completed: true }, { completed: false }]);
  });

  test(`${role} email selection checkbox stays native and keyboard-operable`, async ({ page }) => {
    const path = await installEmailApi(page, role);
    await page.goto(path, { waitUntil: "domcontentloaded" });

    const selectAll = page.getByRole("checkbox", { name: "Select all visible leads" });
    const checkbox = page.getByRole("checkbox", { name: "Select Jamie Smith (jamie@example.test)" });
    await expect(selectAll).toBeVisible();
    await expect(checkbox).toBeVisible();
    await expectNormalCheckboxStyle(selectAll);
    await expectNormalCheckboxStyle(checkbox);
    await selectAll.click();
    await expect(selectAll).toBeChecked();
    await expect(checkbox).toBeChecked();
    await expect(page.locator(".email-count")).toHaveText("1 selected");
    await expectNormalCheckboxStyle(selectAll);
    await selectAll.press("Space");
    await expect(selectAll).not.toBeChecked();
    await expect(checkbox).not.toBeChecked();

    await checkbox.click();
    await expect(checkbox).toBeChecked();
    await expect(page.locator(".email-count")).toHaveText("1 selected");
    await expectNormalCheckboxStyle(checkbox);

    await checkbox.press("Space");
    await expect(checkbox).not.toBeChecked();
    await expect(page.locator(".email-count")).toHaveText("0 selected");
  });
}
