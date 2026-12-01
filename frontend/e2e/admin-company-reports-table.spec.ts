import { expect, test } from "@playwright/test";

const apiOrigin = "http://127.0.0.1:8001";
const frontendOrigin = "http://127.0.0.1:3187";
const corsHeaders = {
  "access-control-allow-origin": frontendOrigin,
  "access-control-allow-methods": "GET, OPTIONS",
  "access-control-allow-headers": "Authorization, Content-Type",
};

const sales = [
  {
    sale_id: 501,
    product_name: `Long product name ${"for customer use ".repeat(5)}`,
    sale_source: `A long sale source ${"from referral ".repeat(3)}`,
    sale_price: "12000.00",
    sale_discount: "500.00",
    sale_paid: "4500.00",
    created_at: "2026-11-18T10:00:00",
    sale_status: "Confirmed",
    payment_status: "Partially Paid",
  },
  {
    sale_id: 502,
    product_name: "Another product",
    sale_source: "Website",
    sale_price: "2500.00",
    sale_discount: "0.00",
    sale_paid: "2500.00",
    created_at: "2026-11-20T12:30:00",
    sale_status: "Completed",
    payment_status: "Paid",
  },
];

async function mockReport(page: import("@playwright/test").Page) {
  const queries: string[] = [];
  await page.addInitScript(() => {
    window.sessionStorage.setItem("access_token", "synthetic-admin-session");
  });
  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin !== apiOrigin) return route.continue();
    if (request.method() === "OPTIONS") {
      return route.fulfill({ status: 204, headers: corsHeaders });
    }
    if (url.pathname === "/admin/me") {
      return route.fulfill({
        headers: corsHeaders,
        json: { user: { first_name: "Test", last_name: "Admin", user_type_id: 1 } },
      });
    }
    if (url.pathname === "/admin/company-reports/monthly-sales") {
      queries.push(url.search);
      return route.fulfill({ headers: corsHeaders, json: { sales } });
    }
    return route.fulfill({ status: 404, headers: corsHeaders, json: {} });
  });
  return queries;
}

for (const width of [1366, 1440]) {
  test(`Monthly Sales Report fits desktop at ${width}px and preserves report data`, async ({ page }) => {
    const queries = await mockReport(page);
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/admin/company-reports", { waitUntil: "domcontentloaded" });

    const region = page.getByRole("region", { name: "Monthly Sales Report table" });
    const table = region.getByRole("table");
    await expect(table.getByRole("columnheader")).toHaveText([
      "Sale ID",
      "Product",
      "Sale Source",
      "Sale Price",
      "Discount",
      "Payment",
      "Sale Date & Time",
      "Sale Status",
      "Payment Status",
    ]);

    const rows = table.locator("tbody tr");
    await expect(rows).toHaveCount(2);
    await expect(rows.nth(0)).toContainText("501");
    await expect(rows.nth(0)).toContainText("Long product name");
    await expect(rows.nth(0)).toContainText("18/11/2026");
    await expect(rows.nth(0)).toContainText("Confirmed");
    await expect(rows.nth(0)).toContainText("Partially Paid");
    await expect(page.getByText(/^GRAND TOTAL:/)).toContainText("7,000.00");

    const measurements = await region.evaluate((element) => {
      const tableElement = element.querySelector("table")!;
      const header = tableElement.querySelector("thead tr")!;
      const bodyRow = tableElement.querySelector("tbody tr")!;
      return {
        clientWidth: element.clientWidth,
        scrollWidth: element.scrollWidth,
        tableClientWidth: tableElement.clientWidth,
        tableScrollWidth: tableElement.scrollWidth,
        headerHeight: header.getBoundingClientRect().height,
        rowHeight: bodyRow.getBoundingClientRect().height,
        productCellHeight: bodyRow.children[1].getBoundingClientRect().height,
      };
    });
    expect(measurements.scrollWidth).toBeLessThanOrEqual(measurements.clientWidth);
    expect(measurements.tableScrollWidth).toBeLessThanOrEqual(measurements.tableClientWidth);
    expect(measurements.headerHeight).toBeLessThan(60);
    expect(measurements.productCellHeight).toBeGreaterThan(44);
    expect(measurements.rowHeight).toBeGreaterThanOrEqual(measurements.productCellHeight);

    const filters = page.locator(".company-report-filters");
    await filters.locator("select").nth(0).selectOption("10");
    await filters.locator("select").nth(1).selectOption("2025");
    await page.getByRole("button", { name: "Search" }).click();
    await expect.poll(() => queries.some((query) => query.includes("month=10") && query.includes("year=2025"))).toBe(true);
    await expect(page.getByText(/^GRAND TOTAL:/)).toContainText("7,000.00");
  });
}

test("Monthly Sales Report remains usable on mobile", async ({ page }) => {
  await mockReport(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/admin/company-reports", { waitUntil: "domcontentloaded" });

  const region = page.getByRole("region", { name: "Monthly Sales Report table" });
  await expect(region.getByRole("columnheader")).toHaveCount(9);
  await expect(region).toContainText("Long product name");
  await expect(page.getByText(/^GRAND TOTAL:/)).toContainText("7,000.00");
});
