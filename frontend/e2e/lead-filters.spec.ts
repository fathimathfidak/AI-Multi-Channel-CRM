import { expect, test, type Locator, type Page } from "@playwright/test";

const apiOrigin = "http://127.0.0.1:8001";
const frontendOrigin = "http://127.0.0.1:3187";
const corsHeaders = {
  "access-control-allow-origin": frontendOrigin,
  "access-control-allow-methods": "GET, OPTIONS",
  "access-control-allow-headers": "Authorization, Content-Type",
};

function leadsPayload(page: number, leads: Record<string, unknown>[] = []) {
  return {
    leads,
    current_page: page,
    page_size: 50,
    total_count: 51,
    total_pages: 2,
    has_next: page < 2,
    has_previous: page > 1,
  };
}

function queryMatches(
  query: Record<string, string>,
  page: string,
) {
  return query.page === page
    && query.page_size === "50"
    && query.search === "Jamie Smith"
    && query.market_source_id === "5"
    && query.priority_id === "2"
    && query.from_date === "2026-09-01"
    && query.to_date === "2026-09-30";
}

async function filterControlBox(locator: Locator) {
  const box = await locator.boundingBox();
  if (!box) throw new Error("Expected lead filter control to be visible.");
  return box;
}

async function expectAdminWideFilterLayout(page: Page) {
  const search = await filterControlBox(page.getByLabel("Search leads"));
  const source = await filterControlBox(page.getByLabel("Lead source"));
  const priority = await filterControlBox(page.getByLabel("Priority"));
  const fromDate = await filterControlBox(page.getByLabel("From date"));
  const toDate = await filterControlBox(page.getByLabel("To date"));
  const assignment = await filterControlBox(page.getByLabel("Assignment"));
  const clear = await filterControlBox(
    page.getByRole("button", { name: "Clear filters" }),
  );
  const firstRow = [search.y, source.y, priority.y];
  const secondRow = [fromDate.y, toDate.y, assignment.y, clear.y];

  expect(Math.max(...firstRow) - Math.min(...firstRow)).toBeLessThanOrEqual(1);
  expect(Math.max(...secondRow) - Math.min(...secondRow)).toBeLessThanOrEqual(1);
  expect(secondRow[0]).toBeGreaterThan(firstRow[0]);
  expect(search.width).toBeGreaterThanOrEqual(source.width * 2);
  expect(clear.x + clear.width).toBeCloseTo(priority.x + priority.width, 1);
}

test("Admin lead filters combine, paginate, and clear", async ({ page }) => {
  const leadQueries: Record<string, string>[] = [];

  await page.addInitScript(() => {
    window.sessionStorage.setItem("access_token", "synthetic-admin-session");
  });
  await page.route(`${apiOrigin}/**`, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (request.method() === "OPTIONS") {
      return route.fulfill({ status: 204, headers: corsHeaders });
    }
    if (url.pathname === "/admin/me") {
      return route.fulfill({
        headers: corsHeaders,
        json: {
          user: {
            first_name: "Synthetic",
            last_name: "Admin",
            user_type_id: 1,
          },
        },
      });
    }
    if (url.pathname === "/admin/lead-options") {
      return route.fulfill({
        headers: corsHeaders,
        json: {
          market_sources: [{ market_source_id: 5, name: "WhatsApp" }],
          priorities: [{ priority_id: 2, name: "HOT" }],
          sales_persons: [{
            user_id: 22,
            first_name: "Jamie",
            last_name: "Smith",
          }],
        },
      });
    }
    if (url.pathname === "/admin/leads") {
      const query = Object.fromEntries(url.searchParams.entries());
      leadQueries.push(query);
      return route.fulfill({
        headers: corsHeaders,
        json: leadsPayload(Number(query.page)),
      });
    }
    return route.fulfill({ headers: corsHeaders, json: {} });
  });

  await page.goto("/admin/leads", { waitUntil: "domcontentloaded" });
  const searchInput = page.getByLabel("Search leads");
  await expect(searchInput).toBeVisible();
  await expect(
    page.getByLabel("Lead source").locator('option[value="5"]'),
  ).toHaveCount(1);
  const viewport = page.viewportSize();
  if (viewport && viewport.width > 720) {
    await expectAdminWideFilterLayout(page);
    if (viewport.width > 900) {
      await page.setViewportSize({ width: 768, height: viewport.height });
      await expectAdminWideFilterLayout(page);
      await page.setViewportSize(viewport);
    }
  } else {
    const searchBox = await filterControlBox(searchInput);
    const sourceBox = await filterControlBox(page.getByLabel("Lead source"));
    const assignmentBox = await filterControlBox(page.getByLabel("Assignment"));
    const clearBox = await filterControlBox(
      page.getByRole("button", { name: "Clear filters" }),
    );
    expect(searchBox.width).toBeGreaterThan(sourceBox.width);
    expect(assignmentBox.y).toBeCloseTo(clearBox.y, 0);
  }
  await searchInput.fill("Jamie Smith");
  await page.getByLabel("Lead source").selectOption("5");
  await page.getByLabel("Priority").selectOption("2");
  await page.getByLabel("From date").fill("2026-09-01");
  await page.getByLabel("To date").fill("2026-09-30");
  await page.getByLabel("Assignment").selectOption("salesperson:22");

  await expect.poll(() => leadQueries.some((query) => queryMatches(query, "1")))
    .toBe(true);
  await page.getByRole("button", { name: "Next" }).click();
  await expect.poll(() => leadQueries.some((query) => queryMatches(query, "2")))
    .toBe(true);

  await page.getByRole("button", { name: "Clear filters" }).click();
  await expect.poll(() => leadQueries.some((query) => (
    query.page === "1"
    && query.page_size === "50"
    && !query.search
    && !query.market_source_id
    && !query.priority_id
    && !query.from_date
    && !query.to_date
    && !query.assignment_status
    && !query.salesperson_id
  ))).toBe(true);
});

test("Salesperson lead filters combine, paginate, and clear", async ({ page }) => {
  const leadQueries: Record<string, string>[] = [];

  await page.addInitScript(() => {
    window.sessionStorage.setItem("access_token", "synthetic-salesperson-session");
  });
  await page.route(`${apiOrigin}/**`, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (request.method() === "OPTIONS") {
      return route.fulfill({ status: 204, headers: corsHeaders });
    }
    if (url.pathname === "/staff/sales-person/me") {
      return route.fulfill({
        headers: corsHeaders,
        json: {
          user: {
            user_id: 22,
            first_name: "Jamie",
            last_name: "Smith",
            email: "jamie@example.test",
            user_type_id: 3,
          },
        },
      });
    }
    if (url.pathname === "/sales-person/notifications") {
      return route.fulfill({
        headers: corsHeaders,
        json: { notifications: [], unread_count: 0 },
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
    if (url.pathname === "/staff/sales-person/leads") {
      const query = Object.fromEntries(url.searchParams.entries());
      leadQueries.push(query);
      return route.fulfill({
        headers: corsHeaders,
        json: leadsPayload(Number(query.page), [{
          lead_id: 501,
          name: "Jamie Smith",
          company: "Synthetic Company",
          email: "jamie@example.test",
          phone: "+15550000001",
          source: "WhatsApp",
          message: null,
          campaign_id: null,
          location: null,
          priority: "HOT",
          created_at: "2026-09-15T12:00:00",
          updated_at: "2026-09-15T12:00:00",
        }]),
      });
    }
    return route.fulfill({ headers: corsHeaders, json: {} });
  });

  await page.goto("/sales-person/leads", { waitUntil: "domcontentloaded" });
  const searchInput = page.getByLabel("Search leads");
  await expect(searchInput).toBeVisible();
  await expect(
    page.getByLabel("Lead source").locator('option[value="5"]'),
  ).toHaveCount(1);
  await searchInput.fill("Jamie Smith");
  await page.getByLabel("Lead source").selectOption("5");
  await page.getByLabel("Priority").selectOption("2");
  await page.getByLabel("From date").fill("2026-09-01");
  await page.getByLabel("To date").fill("2026-09-30");

  await expect.poll(() => leadQueries.some((query) => queryMatches(query, "1")))
    .toBe(true);
  await page.getByRole("button", { name: "Next" }).click();
  await expect.poll(() => leadQueries.some((query) => queryMatches(query, "2")))
    .toBe(true);

  await page.getByRole("button", { name: "Clear filters" }).click();
  await expect.poll(() => leadQueries.some((query) => (
    query.page === "1"
    && query.page_size === "50"
    && !query.search
    && !query.market_source_id
    && !query.priority_id
    && !query.from_date
    && !query.to_date
  ))).toBe(true);
});
