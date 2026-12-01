import { expect, test } from "@playwright/test";

const apiOrigin = "http://127.0.0.1:8001";
const frontendOrigin = "http://127.0.0.1:3187";
const corsHeaders = {
  "access-control-allow-origin": frontendOrigin,
  "access-control-allow-methods": "GET, OPTIONS",
  "access-control-allow-headers": "Authorization, Content-Type",
};

function installSession(page: import("@playwright/test").Page, role: "admin" | "manager") {
  return page.addInitScript((roleName) => {
    window.sessionStorage.setItem(
      "access_token",
      roleName === "admin" ? "synthetic-admin-session" : "synthetic-manager-session",
    );
  }, role);
}

async function expectPersonFilterLayout(
  page: import("@playwright/test").Page,
  containerSelector: string,
) {
  const panel = page.locator(".person-filter-panel");
  await expect(panel).toBeVisible();
  const measurements = await panel.evaluate((element, selector) => {
    const search = element.querySelector(".person-filter-search");
    const searchInput = element.querySelector(".person-filter-search input");
    const labels = element.querySelectorAll("label");
    const status = labels[1];
    const statusSelect = status?.querySelector("select");
    const clear = element.querySelector(".lead-filter-reset");
    const container = document.querySelector(selector);
    if (!search || !searchInput || !status || !statusSelect || !clear || !container) return null;

    const bounds = (node: Element) => {
      const rect = node.getBoundingClientRect();
      return { left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom, width: rect.width, height: rect.height };
    };
    const panelBounds = bounds(element);
    const panelStyle = getComputedStyle(element);
    return {
      panel: panelBounds,
      panelContentRight: panelBounds.right
        - parseFloat(panelStyle.paddingRight)
        - parseFloat(panelStyle.borderRightWidth),
      container: bounds(container),
      search: bounds(search),
      searchInput: bounds(searchInput),
      status: bounds(status),
      statusSelect: bounds(statusSelect),
      clear: bounds(clear),
      statusOptions: Array.from(statusSelect.options, (option) => option.textContent?.trim()),
      viewportWidth: document.documentElement.clientWidth,
      innerWidth: window.innerWidth,
      mobileBreakpoint: window.matchMedia("(max-width: 720px)").matches,
      panelScrollWidth: element.scrollWidth,
      panelClientWidth: element.clientWidth,
    };
  }, containerSelector);
  if (!measurements) throw new Error("Person filter controls are missing.");
  expect(measurements.panel.left).toBeCloseTo(measurements.container.left, 0);
  expect(measurements.panel.right).toBeCloseTo(measurements.container.right, 0);
  expect(measurements.statusSelect.width).toBeCloseTo(measurements.clear.width, 0);
  expect(measurements.statusSelect.height).toBeCloseTo(measurements.clear.height, 0);
  expect(measurements.statusOptions).toEqual(["All", "Active", "Inactive"]);
  expect(measurements.searchInput.height).toBeCloseTo(2.55 * 16, 0);

  if ((page.viewportSize()?.width ?? 1280) <= 720) {
    expect(measurements.search.top).toBeLessThan(measurements.status.top);
    expect(measurements.status.top).toBeLessThan(measurements.clear.top);
    expect(measurements.panel.width).toBeLessThanOrEqual(measurements.viewportWidth);
    expect(measurements.panelScrollWidth).toBeLessThanOrEqual(measurements.panelClientWidth);
    expect(measurements.searchInput.width).toBeCloseTo(measurements.search.width, 0);
    return;
  }

  expect(measurements.searchInput.width).toBeGreaterThan(measurements.statusSelect.width);
  expect(measurements.searchInput.width).toBeGreaterThan(
    measurements.statusSelect.width + measurements.clear.width,
  );
  expect(measurements.status.width).toBeCloseTo(180, 0);
  expect(measurements.clear.right).toBeCloseTo(measurements.panelContentRight, 0);
  expect(measurements.searchInput.top).toBeLessThan(measurements.statusSelect.top + 1);
  expect(measurements.statusSelect.top).toBeCloseTo(measurements.clear.top, 0);
  expect(measurements.search.right).toBeLessThan(measurements.status.left);
  expect(measurements.status.right).toBeLessThan(measurements.clear.left);
}

test("Admin person lists combine search and status filters", async ({ page }) => {
  await installSession(page, "admin");
  const requests: string[] = [];
  await page.route(`${apiOrigin}/**`, async (route) => {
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
    if (
      url.pathname === "/admin/sales-persons"
      || url.pathname === "/admin/business-managers"
    ) {
      requests.push(`${url.pathname}?${url.searchParams.toString()}`);
      const search = url.searchParams.get("search") || "";
      const status = url.searchParams.get("status") || "all";
      const row = {
        user_id: 22,
        first_name: "Jamie",
        last_name: "Smith",
        email: "jamie.smith@example.com",
        phone: "+1 (555) 000-0022",
        status: status === "inactive" ? 2 : 1,
      };
      const matches =
        (!search || `${row.first_name} ${row.last_name} ${row.email} ${row.phone}`
          .toLowerCase().includes(search.toLowerCase()));
      const payload = matches ? [row] : [];
      const key = url.pathname.endsWith("sales-persons")
        ? "sales_persons"
        : "business_managers";
      return route.fulfill({
        headers: corsHeaders,
        json: {
          [key]: payload,
          current_page: 1,
          page_size: 50,
          total_count: payload.length,
          total_pages: payload.length ? 1 : 0,
          has_next: false,
          has_previous: false,
        },
      });
    }
    return route.fulfill({ headers: corsHeaders, json: {} });
  });

  await page.goto("/admin/sales-persons", { waitUntil: "domcontentloaded" });
  await expectPersonFilterLayout(page, ".leads-table-wrap");
  await expect(page.locator(".person-filter-search")).toContainText("Search Sales Persons");
  const search = page.getByPlaceholder("Search by name, email, or phone...");
  await expect(search).toBeVisible();
  await search.fill("jamie");
  await page.getByLabel("Status").selectOption("active");
  await expect(page.getByRole("cell", { name: "Jamie", exact: true })).toBeVisible();
  await expect(search).toHaveValue("jamie");
  await expect.poll(() => requests.some((request) => {
    const [path, query] = request.split("?");
    const params = new URLSearchParams(query);
    return path === "/admin/sales-persons"
      && params.get("search") === "jamie"
      && params.get("status") === "active";
  })).toBe(true);
  for (const term of ["Smith", "Jamie Smith", "jamie.smith@example.com"]) {
    await search.fill(term);
    await expect(page.getByRole("cell", { name: "Jamie", exact: true })).toBeVisible();
    await expect.poll(() => requests.some((request) => {
      const [path, query] = request.split("?");
      return path === "/admin/sales-persons"
        && new URLSearchParams(query).get("search") === term;
    })).toBe(true);
  }
  await search.fill("555");
  await expect(page.getByRole("cell", { name: "Jamie", exact: true })).toBeVisible();
  await search.fill("22");
  await expect(page.getByRole("cell", { name: "22", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Clear Filters" }).click();
  await expect(search).toHaveValue("");
  await expect(page.getByLabel("Status")).toHaveValue("all");

  await page.goto("/admin/business-managers", { waitUntil: "domcontentloaded" });
  await expectPersonFilterLayout(page, ".leads-table-wrap");
  await expect(page.locator(".person-filter-search")).toContainText("Search Business Managers");
  const managerSearch = page.getByPlaceholder("Search by name, email, or phone...");
  await managerSearch.fill("Jamie Smith");
  await expect(page.getByRole("cell", { name: "Jamie", exact: true })).toBeVisible();
  await managerSearch.fill("jamie.smith@example.com");
  await expect(page.getByRole("cell", { name: "Jamie", exact: true })).toBeVisible();
  await managerSearch.fill("555");
  await page.getByLabel("Status").selectOption("inactive");
  await expect(page.getByRole("cell", { name: "Jamie", exact: true })).toBeVisible();
  await managerSearch.fill("no-match");
  await expect(page.getByText("No Business Managers available")).toBeVisible();
  await managerSearch.fill("22");
  await expect(page.getByRole("cell", { name: "22", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Clear Filters" }).click();
  await expect(managerSearch).toHaveValue("");
  await expect(page.getByLabel("Status")).toHaveValue("all");
});

test("Business Manager salesperson page is scoped and responsive", async ({ page }) => {
  await installSession(page, "manager");
  await page.route(`${apiOrigin}/**`, async (route) => {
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
            user_id: 20,
            first_name: "Manager",
            user_type_id: 2,
            status: 1,
          },
        },
      });
    }
    if (url.pathname === "/staff/business-manager/sales-persons") {
      return route.fulfill({
        headers: corsHeaders,
        json: {
          sales_persons: [
            {
              user_id: 22,
              first_name: "Aisha",
              last_name: "Agent",
              email: "aisha@example.com",
              phone: "+15550000022",
              status: 1,
              lead_count: 4,
            },
          ],
          current_page: 1,
          page_size: 50,
          total_count: 1,
          total_pages: 1,
          has_next: false,
          has_previous: false,
        },
      });
    }
    return route.fulfill({ headers: corsHeaders, json: {} });
  });

  await page.goto("/business-manager/sales-persons", {
    waitUntil: "domcontentloaded",
  });
  await expectPersonFilterLayout(page, ".staff-list");
  await expect(page.locator(".person-filter-search")).toContainText("Search Sales Persons");
  const search = page.getByPlaceholder("Search by name, email, or phone...");
  await expect(search)
    .toBeVisible();
  await search.fill("22");
  await expect(page.getByText("Aisha Agent")).toBeVisible();
  for (const term of ["aisha", "Agent", "Aisha Agent", "aisha@example.com"]) {
    await search.fill(term);
    await expect(page.getByText("Aisha Agent")).toBeVisible();
  }
  await search.fill("15550000022");
  await expect(page.getByText("Aisha Agent")).toBeVisible();
  await page.getByLabel("Status").selectOption("active");
  await expect(page.getByText("Aisha Agent")).toBeVisible();
  await page.getByRole("button", { name: "Clear Filters" }).click();
  await expect(search).toHaveValue("");
  await expect(page.getByLabel("Status")).toHaveValue("all");

  const viewport = page.viewportSize();
  if (viewport && viewport.width <= 720) {
    const overflow = await page.evaluate(() =>
      document.documentElement.scrollWidth > document.documentElement.clientWidth
    );
    expect(overflow).toBe(false);
  }
});
