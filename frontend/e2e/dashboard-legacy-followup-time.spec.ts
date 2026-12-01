import { expect, test, type Page, type Route } from "@playwright/test";

const apiOrigin = "http://127.0.0.1:8001";
const frontendOrigin = "http://127.0.0.1:3187";
const corsHeaders = {
  "access-control-allow-origin": frontendOrigin,
  "access-control-allow-methods": "GET, OPTIONS",
  "access-control-allow-headers": "Authorization, Content-Type",
};

const legacyTimestamp = "2026-11-30T12:00:00";
const standardizedTimestamp = "2026-11-30T06:30:00";
const notifications = [
  {
    notification_id: 71,
    type: 1,
    lead_id: 501,
    task_id: null,
    title: "Legacy notification",
    message: "Legacy timestamp",
    created_at: legacyTimestamp,
    is_read: false,
    read_at: null,
    timestamp_metadata: {},
  },
  {
    notification_id: 72,
    type: 1,
    lead_id: 502,
    task_id: null,
    title: "Standardized notification",
    message: "UTC timestamp",
    created_at: standardizedTimestamp,
    is_read: false,
    read_at: null,
    timestamp_metadata: { created_at: "utc-v1" },
  },
];
const followups = [
  {
    follow_id: 51,
    lead_id: 501,
    lead_name: "Legacy Follow-up",
    followup_type: "Call",
    scheduled_at: legacyTimestamp,
    status: "Scheduled",
    is_overdue: false,
    is_today: true,
    salesperson_id: 8,
    salespersons: "Alex Staff",
  },
  {
    follow_id: 52,
    lead_id: 502,
    lead_name: "Standardized Follow-up",
    followup_type: "Call",
    scheduled_at: standardizedTimestamp,
    timestamp_metadata: { scheduled_at: "utc-v1" },
    status: "Scheduled",
    is_overdue: false,
    is_today: true,
    salesperson_id: 8,
    salespersons: "Alex Staff",
  },
];

const businessManagerDashboard = {
  manager: { first_name: "Taylor", last_name: "Manager" },
  period: "this_month",
  summary: {
    total_salespersons: 1,
    total_assigned_leads: 2,
    new_leads: 0,
    pending_leads: 2,
    converted_leads: 0,
  },
  pipeline: [],
  pipeline_basis: "test",
  salespersons: [],
  followups: {
    pending: 2,
    overdue: 0,
    completed: 0,
    today_count: 2,
    completed_period_basis: "scheduled_date",
    today: followups,
  },
  tasks: [],
  recent_activities: [],
};

const salesPersonDashboard = {
  salesperson: { first_name: "Alex", last_name: "Staff" },
  period: "this_month",
  summary: {
    total_leads: 2,
    new_leads: 0,
    pending_leads: 2,
    converted_leads: 0,
  },
  followups: {
    pending: 2,
    overdue: 0,
    completed: 0,
    today_count: 2,
    completed_period_basis: "scheduled_date",
    today: followups,
  },
  pipeline: [],
  pending_tasks: [],
  recent_activities: [],
};

async function installApi(page: Page) {
  await page.addInitScript(() => {
    window.sessionStorage.setItem("access_token", "synthetic-dashboard-session");
  });
  await page.route(`${apiOrigin}/**`, async (route: Route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (request.method() === "OPTIONS") {
      return route.fulfill({ status: 204, headers: corsHeaders });
    }
    if (url.pathname === "/staff/business-manager/me") {
      return route.fulfill({
        headers: corsHeaders,
        json: {
          user: {
            user_id: 7,
            first_name: "Taylor",
            last_name: "Manager",
            email: "manager@example.test",
            user_type_id: 2,
          },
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
            email: "staff@example.test",
            user_type_id: 3,
          },
        },
      });
    }
    if (url.pathname === "/sales-person/notifications") {
      return route.fulfill({
        headers: corsHeaders,
        json: { notifications, unread_count: notifications.length },
      });
    }
    if (url.pathname === "/business-manager/dashboard") {
      return route.fulfill({
        headers: corsHeaders,
        json: businessManagerDashboard,
      });
    }
    if (url.pathname === "/sales-person/dashboard") {
      return route.fulfill({
        headers: corsHeaders,
        json: salesPersonDashboard,
      });
    }
    return route.fulfill({ status: 404, headers: corsHeaders, json: {} });
  });
}

for (const timezoneId of ["Asia/Kolkata", "UTC", "America/Los_Angeles"]) {
  test.describe(`Dashboard legacy follow-up time in ${timezoneId}`, () => {
    test.use({ timezoneId });

    test("keeps legacy local display and formats marked values in IST", async ({ page }) => {
      await installApi(page);
      const expectedLegacy = await page.evaluate((value) => new Intl.DateTimeFormat(
        "en-IN",
        { hour: "numeric", minute: "2-digit" },
      ).format(new Date(value)), legacyTimestamp);
      const expectedStandardized = await page.evaluate((value) => new Intl.DateTimeFormat(
        "en-IN",
        { hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata" },
      ).format(new Date(`${value}Z`)), standardizedTimestamp);
      const expectedLegacyNotification = await page.evaluate((value) => new Intl.DateTimeFormat(
        "en-IN",
        { dateStyle: "medium", timeStyle: "short" },
      ).format(new Date(value)), legacyTimestamp);
      const expectedStandardizedNotification = await page.evaluate((value) => new Intl.DateTimeFormat(
        "en-IN",
        { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata" },
      ).format(new Date(`${value}Z`)), standardizedTimestamp);

      await page.goto("/business-manager", { waitUntil: "domcontentloaded" });
      await expect(
        page.getByRole("link", { name: /^Legacy Follow-up/ }).locator("..").locator("time"),
      ).toHaveText(expectedLegacy);
      await expect(
        page.getByRole("link", { name: /^Standardized Follow-up/ }).locator("..").locator("time"),
      ).toHaveText(expectedStandardized);

      await page.goto("/sales-person", { waitUntil: "domcontentloaded" });
      await expect(
        page.getByRole("link", { name: /^Legacy Follow-up/ }).locator("..").locator("time"),
      ).toHaveText(expectedLegacy);
      await expect(
        page.getByRole("link", { name: /^Standardized Follow-up/ }).locator("..").locator("time"),
      ).toHaveText(expectedStandardized);
      await page.getByRole("button", { name: "Notifications, 2 unread" }).click();
      const legacyNotification = page.locator(".staff-notification-content")
        .filter({ hasText: "Legacy notification" });
      const standardizedNotification = page.locator(".staff-notification-content")
        .filter({ hasText: "Standardized notification" });
      await expect(legacyNotification.locator("time"))
        .toHaveText(expectedLegacyNotification);
      await expect(standardizedNotification.locator("time"))
        .toHaveText(expectedStandardizedNotification);
    });
  });
}
