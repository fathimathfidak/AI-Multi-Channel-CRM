import { expect, test } from "@playwright/test";

const apiOrigin = "http://127.0.0.1:8001";
const frontendOrigin = "http://127.0.0.1:3187";
const corsHeaders = {
  "access-control-allow-origin": frontendOrigin,
  "access-control-allow-methods": "GET, OPTIONS",
  "access-control-allow-headers": "Authorization, Content-Type",
};

const paymentOptions = {
  products: [],
  leads: [
    { id: 42, name: "Test Person", company: "Test Company" },
    { id: 43, name: "Other Person", company: "Other Company" },
  ],
  payment_statuses: [
    { id: 1, label: "pending" },
    { id: 3, label: "paid" },
  ],
  sale_statuses: [{ id: 2, label: "confirmed" }],
};

function paymentSale(overrides: Record<string, unknown> = {}) {
  return {
    sale_id: 501,
    product_id: "1",
    product_name: "Test-only product fixture",
    cost_price: "0",
    lead_id: "42",
    invoice_id: "INV-TEST-501",
    sale_price: "3000",
    sale_paid: "2500",
    sale_due: "500",
    sale_tax: "0",
    sale_discount: "0",
    sale_status: "2",
    payment_status: "3",
    payment_method: "Test-only method fixture",
    description: "Test-only payment fixture",
    created_at: "2026-11-18T10:00:00",
    created_by: "Test Admin",
    ...overrides,
  };
}

async function mockAdminSession(page: import("@playwright/test").Page) {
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
            first_name: "Test",
            last_name: "Admin",
            user_type_id: 1,
          },
        },
      });
    }
    if (url.pathname === "/admin/sales/options") {
      return route.fulfill({ headers: corsHeaders, json: paymentOptions });
    }
    return route.fulfill({ headers: corsHeaders, json: { sales: [] } });
  });
}

test("Admin Payments shows a truthful empty state when there are no sales", async ({
  page,
}) => {
  await mockAdminSession(page);

  await page.goto("/admin/payments");

  await expect(page.getByRole("heading", { name: "Payments", level: 1 })).toBeVisible();
  await expect(page.locator(".admin-dashboard-kpi-card")).toHaveCount(4);
  await expect(page.locator(".admin-dashboard-kpi-card").first().locator("strong")).toHaveText("0");
  await expect(page.getByRole("table")).toBeVisible();
  await expect(page.getByRole("columnheader")).toHaveText([
    "Invoice ID",
    "Sale ID",
    "Lead / Company",
    "Product",
    "Sale Date",
    "Sale Amount",
    "Paid Amount",
    "Due Amount",
    "Payment Status",
    "Payment Method",
    "Sale Status",
  ]);
  await expect(page.getByLabel("Search payments")).toBeVisible();
  await expect(page.getByLabel("Payment status")).toBeVisible();
  await expect(page.getByLabel("Payment method")).toBeVisible();
  await expect(page.getByLabel("From date")).toBeVisible();
  await expect(page.getByLabel("To date")).toBeVisible();
  await expect(page.getByRole("cell", { name: "No payment records yet." })).toBeVisible();
  await expect(page.getByLabel("Payment method").locator("option")).toHaveCount(1);
  await expect(page.getByRole("button", { name: /edit|delete|record payment/i })).toHaveCount(0);
});

test("Admin Payments uses the existing Admin-only route authorization", async ({
  page,
}) => {
  await page.addInitScript(() => {
    window.sessionStorage.setItem("access_token", "synthetic-non-admin-session");
  });
  await page.route(`${apiOrigin}/**`, async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/admin/me") {
      return route.fulfill({
        status: 403,
        headers: corsHeaders,
        json: { detail: "Administrator access required" },
      });
    }
    return route.fulfill({ status: 404, headers: corsHeaders, json: {} });
  });

  await page.goto("/admin/payments");

  await expect(page).toHaveURL(`${frontendOrigin}/`);
  await expect(page.getByRole("heading", { name: "Payments" })).toHaveCount(0);
});

test("Admin Payments reports API failures instead of showing an empty state", async ({
  page,
}) => {
  await mockAdminSession(page);
  await page.route(`${apiOrigin}/admin/sales`, async (route) => route.fulfill({
    status: 500,
    headers: corsHeaders,
    json: { detail: "Sales could not be loaded." },
  }));

  await page.goto("/admin/payments");

  await expect(page.locator(".form-error")).toContainText(
    "Sales could not be loaded.",
  );
  await expect(page.locator(".admin-dashboard-kpi-card")).toHaveCount(4);
  await expect(page.getByRole("table")).toBeVisible();
  await expect(page.getByRole("cell", { name: "Payment records could not be loaded." })).toBeVisible();
});

test("Admin Payments filters reflow across desktop, tablet, and mobile widths", async ({
  page,
}) => {
  await mockAdminSession(page);
  await page.goto("/admin/payments");

  for (const width of [1440, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(page.getByLabel("Search payments")).toBeVisible();
    await expect(page.getByLabel("Payment status")).toBeVisible();
    await expect(page.getByLabel("Payment method")).toBeVisible();
    await expect(page.getByLabel("From date")).toBeVisible();
    await expect(page.getByLabel("To date")).toBeVisible();
    await expect(page.getByRole("button", { name: "Clear Filters" })).toBeVisible();

    const hasHorizontalOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    expect(hasHorizontalOverflow).toBe(false);
  }

  await page.setViewportSize({ width: 1440, height: 900 });
  const searchWidth = await page.getByLabel("Search payments").evaluate(
    (element) => element.getBoundingClientRect().width,
  );
  const statusWidth = await page.getByLabel("Payment status").evaluate(
    (element) => element.getBoundingClientRect().width,
  );
  expect(searchWidth).toBeGreaterThan(statusWidth * 0.9);

  const toDateBox = await page.getByLabel("To date").boundingBox();
  const clearButtonBox = await page
    .getByRole("button", { name: "Clear Filters" })
    .boundingBox();
  expect(toDateBox).not.toBeNull();
  expect(clearButtonBox).not.toBeNull();
  expect(Math.abs(clearButtonBox!.y - toDateBox!.y)).toBeLessThan(2);
  expect(clearButtonBox!.x).toBeGreaterThan(toDateBox!.x + toDateBox!.width);
});

test("Admin Payments table scrolls inside its viewport with sticky headers", async ({
  page,
}) => {
  await mockAdminSession(page);
  await page.route(`${apiOrigin}/admin/sales`, async (route) => route.fulfill({
    headers: corsHeaders,
    json: {
      sales: Array.from({ length: 32 }, (_, index) => paymentSale({
        sale_id: 700 + index,
        invoice_id: `INV-TEST-${700 + index}`,
        product_name: "Test-only wide product fixture ".repeat(4),
      })),
    },
  }));

  await page.setViewportSize({ width: 1366, height: 768 });
  await page.goto("/admin/payments");

  const viewport = page.getByRole("region", { name: "Payments table" });
  await expect(viewport).toBeVisible();
  const initialMetrics = await viewport.evaluate((element) => ({
    clientHeight: element.clientHeight,
    clientWidth: element.clientWidth,
    scrollHeight: element.scrollHeight,
    scrollWidth: element.scrollWidth,
  }));
  expect(initialMetrics.scrollHeight).toBeGreaterThan(initialMetrics.clientHeight);
  expect(initialMetrics.scrollWidth).toBeGreaterThan(initialMetrics.clientWidth);

  const columnMetrics = await page.evaluate(() => {
    const names = [
      "Lead / Company",
      "Payment Method",
      "Payment Status",
    ];
    const columns = names.map((name) => {
      const header = Array.from(document.querySelectorAll("th")).find(
        (element) => element.textContent?.trim() === name,
      );
      if (!header) return null;
      const rect = header.getBoundingClientRect();
      const style = getComputedStyle(header);
      return {
        name,
        width: rect.width,
        paddingLeft: parseFloat(style.paddingLeft),
        paddingRight: parseFloat(style.paddingRight),
      };
    });
    return {
      columns,
      documentHasHorizontalOverflow:
        document.documentElement.scrollWidth > window.innerWidth,
    };
  });
  expect(columnMetrics.documentHasHorizontalOverflow).toBe(false);
  for (const column of columnMetrics.columns) {
    expect(column).not.toBeNull();
    expect(column!.paddingLeft).toBeGreaterThanOrEqual(16);
    expect(column!.paddingRight).toBeGreaterThanOrEqual(16);
  }
  const leadColumn = columnMetrics.columns.find(
    (column) => column?.name === "Lead / Company",
  );
  const paymentMethodColumn = columnMetrics.columns.find(
    (column) => column?.name === "Payment Method",
  );
  const paymentStatusColumn = columnMetrics.columns.find(
    (column) => column?.name === "Payment Status",
  );
  expect(leadColumn!.width).toBeGreaterThanOrEqual(220);
  expect(paymentMethodColumn!.width).toBeGreaterThanOrEqual(180);
  expect(paymentStatusColumn!.width).toBeGreaterThanOrEqual(180);

  const header = page.getByRole("columnheader").first();
  const initialHeaderTop = (await header.boundingBox())?.y;
  await viewport.evaluate((element) => { element.scrollTop = 300; });
  const scrolledHeaderTop = (await header.boundingBox())?.y;
  expect(initialHeaderTop).toBeDefined();
  expect(scrolledHeaderTop).toBeDefined();
  expect(Math.abs((scrolledHeaderTop ?? 0) - (initialHeaderTop ?? 0))).toBeLessThan(2);

  for (const viewportSize of [
    { width: 1366, height: 768 },
    { width: 1280, height: 720 },
  ]) {
    await page.setViewportSize(viewportSize);
    const viewportBounds = await viewport.boundingBox();
    expect(await viewport.isVisible(), JSON.stringify({ viewportSize, viewportBounds })).toBe(true);
    const hasPageOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth
        || document.documentElement.scrollHeight > window.innerHeight,
    );
    expect(hasPageOverflow).toBe(false);
  }
});

test("Admin Payments combines filters and remains read-only", async ({ page }) => {
  const writes: string[] = [];
  await mockAdminSession(page);
  await page.route(`${apiOrigin}/admin/sales`, async (route) => {
    if (route.request().method() !== "GET") writes.push(route.request().method());
    return route.fulfill({
      headers: corsHeaders,
      json: {
        sales: [
          paymentSale(),
          paymentSale({
            sale_id: 502,
            lead_id: "43",
            invoice_id: "INV-TEST-502",
            sale_price: "2000",
            sale_paid: "0",
            sale_due: "2000",
            payment_status: "1",
            payment_method: "Another test-only method fixture",
            created_at: "2026-11-10T10:00:00",
          }),
        ],
      },
    });
  });

  await page.goto("/admin/payments");
  await expect(page.getByRole("table")).toBeVisible();
  await expect(page.locator("tbody tr")).toHaveCount(2);
  await expect(
    page.locator(".admin-dashboard-kpi-card")
      .filter({ hasText: "Paid Amount" })
      .locator("strong"),
  ).toHaveText("₹2,500");

  const search = page.getByRole("textbox", { name: "Search payments" });
  for (const searchTerm of ["INV-TEST-501", "501", "Test Person", "Test Company"]) {
    await search.fill(searchTerm);
    await expect(page.locator("tbody tr")).toHaveCount(1);
    await expect(page.getByText("INV-TEST-501")).toBeVisible();
  }
  await search.fill("Test Company");
  await page.getByRole("combobox", { name: "Payment status" }).selectOption("3");
  await page.getByRole("combobox", { name: "Payment method" })
    .selectOption("Test-only method fixture");
  await page.getByLabel("From date").fill("2026-11-18");
  await page.getByLabel("To date").fill("2026-11-18");
  await expect(page.locator("tbody tr")).toHaveCount(1);
  await expect(page.getByText("INV-TEST-501")).toBeVisible();
  await expect(page.getByRole("cell", { name: "Test Person · Test Company" })).toBeVisible();
  await expect(page.getByText("INV-TEST-502")).toHaveCount(0);

  await page.getByRole("button", { name: "Clear Filters" }).click();
  await expect(page.locator("tbody tr")).toHaveCount(2);
  await expect(page.getByRole("button", { name: /edit|delete|record payment/i })).toHaveCount(0);
  expect(writes).toEqual([]);

  const hasHorizontalOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth,
  );
  expect(hasHorizontalOverflow).toBe(false);
});
