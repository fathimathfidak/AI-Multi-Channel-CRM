import { expect, test, type Page, type Route } from "@playwright/test";

const apiOrigin = "http://127.0.0.1:8001";
const frontendOrigin = "http://127.0.0.1:3187";
const corsHeaders = {
  "access-control-allow-origin": frontendOrigin,
  "access-control-allow-methods": "GET, OPTIONS",
  "access-control-allow-headers": "Authorization, Content-Type",
};

const leads = [
  {
    lead_id: 501,
    company: "Legacy Company",
    name: "Legacy Lead",
    email: null,
    phone: null,
    assigned_to_salesperson_id: 8,
    assigned_to_name: "Alex Staff",
    assigned_to_is_active: true,
    source: "Website",
    market_source_id: 1,
    message: null,
    campaign_id: null,
    location: null,
    priority_id: 1,
    priority: "Normal",
    created_at: "2026-11-30T12:00:00",
    updated_at: "2026-11-30T12:00:00",
    timestamp_metadata: {},
  },
  {
    lead_id: 502,
    company: "Standardized Company",
    name: "Standardized Lead",
    email: null,
    phone: null,
    assigned_to_salesperson_id: 8,
    assigned_to_name: "Alex Staff",
    assigned_to_is_active: true,
    source: "Website",
    market_source_id: 1,
    message: null,
    campaign_id: null,
    location: null,
    priority_id: 1,
    priority: "Normal",
    created_at: "2026-11-30T06:30:00",
    updated_at: "2026-11-30T06:30:00",
    timestamp_metadata: { created_at: "utc-v1" },
  },
];

async function installApi(page: Page) {
  await page.addInitScript(() => {
    window.sessionStorage.setItem("access_token", "synthetic-lead-time-session");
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
    if (url.pathname === "/admin/leads") {
      return route.fulfill({
        headers: corsHeaders,
        json: {
          leads,
          current_page: 1,
          page_size: 50,
          total_count: leads.length,
          total_pages: 1,
          has_next: false,
          has_previous: false,
        },
      });
    }
    if (url.pathname === "/staff/sales-person/me") {
      return route.fulfill({
        headers: corsHeaders,
        json: {
          user: {
            user_id: 8,
            first_name: "Alex",
            last_name: "Staff",
            email: "alex@example.test",
            user_type_id: 3,
          },
        },
      });
    }
    if (url.pathname === "/staff/sales-person/leads") {
      return route.fulfill({
        headers: corsHeaders,
        json: {
          leads,
          current_page: 1,
          page_size: 50,
          total_count: leads.length,
          total_pages: 1,
          has_next: false,
          has_previous: false,
        },
      });
    }
    if (url.pathname === "/sales-person/notifications") {
      return route.fulfill({
        headers: corsHeaders,
        json: { notifications: [], unread_count: 0 },
      });
    }
    return route.fulfill({ status: 404, headers: corsHeaders, json: {} });
  });
}

async function expectedTaskDate(
  page: Page,
  value: string,
  timeZone?: string,
): Promise<string> {
  return page.evaluate(({ timestamp, zone }) => {
    const parts = new Intl.DateTimeFormat("en-US", {
      day: "2-digit",
      month: "short",
      year: "numeric",
      hour: "numeric",
      minute: "2-digit",
      hour12: true,
      ...(zone ? { timeZone: zone } : {}),
    }).formatToParts(new Date(zone ? `${timestamp}Z` : timestamp));
    const part = (type: string) => parts.find((item) => item.type === type)?.value ?? "";
    return `${part("day")} ${part("month")} ${part("year")}, ${part("hour")}:${part("minute")} ${part("dayPeriod")}`;
  }, { timestamp: value, zone: timeZone });
}

for (const timezoneId of ["Asia/Kolkata", "UTC", "America/Los_Angeles"]) {
  test.describe(`Lead list legacy timestamps in ${timezoneId}`, () => {
    test.use({ timezoneId });

    test("Admin Leads preserves legacy display and formats marked UTC in IST", async ({ page }) => {
      await installApi(page);
      await page.goto("/admin/leads", { waitUntil: "domcontentloaded" });

      const legacyRow = page.locator("tbody tr").filter({ hasText: "Legacy Lead" });
      const standardizedRow = page.locator("tbody tr").filter({
        hasText: "Standardized Lead",
      });
      await expect(legacyRow.locator(".lead-source time")).toHaveText(
        await expectedTaskDate(page, leads[0].created_at),
      );
      await expect(standardizedRow.locator(".lead-source time")).toHaveText(
        await expectedTaskDate(page, leads[1].created_at, "Asia/Kolkata"),
      );
    });

    test("Sales Person Leads preserves legacy display and formats marked UTC in IST", async ({ page }) => {
      await installApi(page);
      await page.goto("/sales-person/leads", { waitUntil: "domcontentloaded" });

      const legacyRow = page.locator("tbody tr").filter({ hasText: "Legacy Lead" });
      const standardizedRow = page.locator("tbody tr").filter({
        hasText: "Standardized Lead",
      });
      await expect(legacyRow.locator(".staff-leads-source time")).toHaveText(
        await expectedTaskDate(page, leads[0].created_at),
      );
      await expect(standardizedRow.locator(".staff-leads-source time")).toHaveText(
        await expectedTaskDate(page, leads[1].created_at, "Asia/Kolkata"),
      );
    });
  });
}
