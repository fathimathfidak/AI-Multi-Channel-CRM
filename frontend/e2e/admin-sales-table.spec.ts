import { expect, test } from "@playwright/test";

const apiOrigin = "http://127.0.0.1:8001";
const frontendOrigin = "http://127.0.0.1:3187";
const corsHeaders = {
  "access-control-allow-origin": frontendOrigin,
  "access-control-allow-methods": "GET, PATCH, OPTIONS",
  "access-control-allow-headers": "Authorization, Content-Type",
};

const sale = {
  sale_id: 501,
  product_id: "14",
  product_name: `Desk Lamp ${"UnbrokenProductName".repeat(3)}`,
  cost_price: "42.50",
  lead_id: "42",
  invoice_id: "INV-TEST-501",
  sale_price: "125.00",
  sale_paid: "25.00",
  sale_due: "100.00",
  sale_tax: "5.00",
  sale_discount: "0.00",
  sale_status: "2",
  payment_status: "3",
  payment_method: "Card",
  description: "Description remains available in the edit form",
  created_at: "2026-11-18T10:00:00",
  created_by: "Test Admin",
};

type MockSale = typeof sale & {
  timestamp_metadata?: { created_at: string };
};

test("Admin Sales table renders its requested columns and preserves actions and form fields", async ({
  page,
}) => {
  const currentSale: MockSale = { ...sale };
  const patchRequests: Array<Record<string, unknown>> = [];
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
    if (url.pathname === "/admin/sales/options") {
      return route.fulfill({
        headers: corsHeaders,
        json: {
          products: [{ id: 14, label: "Desk Lamp" }],
          leads: [{ id: 42, name: "Jamie Smith", company: "Example Company" }],
          sale_statuses: [{ id: 2, label: "confirmed" }],
          payment_statuses: [{ id: 3, label: "paid" }],
        },
      });
    }
    if (url.pathname === "/admin/sales/pipeline") {
      return route.fulfill({
        headers: corsHeaders,
        json: {
          total_leads: 1,
          draft_sales: 0,
          confirmed_sales: 1,
          completed_sales: 0,
          cancelled_sales: 0,
        },
      });
    }
    if (url.pathname === "/admin/sales/501" && request.method() === "PATCH") {
      const body = request.postDataJSON() as Record<string, unknown>;
      patchRequests.push(body);
      Object.assign(currentSale, body);
      currentSale.product_id = String(currentSale.product_id);
      currentSale.lead_id = String(currentSale.lead_id);
      currentSale.sale_price = String(currentSale.sale_price);
      currentSale.sale_paid = String(currentSale.sale_paid ?? "");
      currentSale.sale_due = String(currentSale.sale_due ?? "");
      currentSale.sale_tax = String(currentSale.sale_tax ?? "");
      currentSale.sale_discount = String(currentSale.sale_discount ?? "");
      currentSale.sale_status = String(currentSale.sale_status);
      currentSale.payment_status = String(currentSale.payment_status);
      currentSale.payment_method = String(currentSale.payment_method ?? "");
      currentSale.description = String(currentSale.description ?? "");
      if (Object.prototype.hasOwnProperty.call(body, "created_at")) {
        currentSale.timestamp_metadata = { created_at: "utc-v1" };
      }
      return route.fulfill({
        headers: corsHeaders,
        json: {
          sale_id: 501,
          created_at: currentSale.created_at,
          timestamp_metadata: currentSale.timestamp_metadata ?? {},
        },
      });
    }
    if (url.pathname === "/admin/sales") {
      return route.fulfill({ headers: corsHeaders, json: { sales: [currentSale] } });
    }
    return route.fulfill({ status: 404, headers: corsHeaders, json: {} });
  });

  await page.setViewportSize({ width: 1366, height: 900 });
  await page.goto("/admin/sales", { waitUntil: "domcontentloaded" });

  const table = page.getByRole("table");
  await expect(table.getByRole("columnheader")).toHaveText([
    "ID",
    "Product",
    "Cost Price",
    "Lead",
    "Invoice ID",
    "Sale Price",
    "Paid",
    "Due",
    "Tax",
    "Status",
    "Payment",
    "Actions",
  ]);
  const row = table.locator("tbody tr");
  await expect(row.locator("td")).toHaveCount(12);
  await expect(row).toContainText("501");
  await expect(row).toContainText("Nov 18, 2026");
  await expect(row.locator("td").nth(3)).toHaveText("Jamie Smith");
  await expect(row).not.toContainText(sale.description);
  await expect(row).toContainText("Paid");
  await expect(row).toContainText("Card");
  await expect(row.locator("td").nth(1)).toContainText(sale.product_name);
  await expect(row.locator("td").nth(1)).toHaveCSS("white-space", "normal");
  await expect(row.locator("td").nth(1)).toHaveCSS("overflow-wrap", "anywhere");
  await expect(row.getByRole("button", { name: "Edit sale 501" })).toHaveText("");
  await expect(row.getByRole("button", { name: "Delete sale 501" })).toHaveText("");
  const originalDisplay = await row.locator("time").textContent();
  expect(originalDisplay).toBeTruthy();

  const tableMetrics = await page.getByRole("region", { name: "Sales table" })
    .evaluate((element) => ({
      clientWidth: element.clientWidth,
      scrollWidth: element.scrollWidth,
      headerFontSize: Number.parseFloat(
        getComputedStyle(element.querySelector("th")!).fontSize,
      ),
    }));
  expect(tableMetrics.scrollWidth).toBeLessThanOrEqual(tableMetrics.clientWidth);
  expect(tableMetrics.headerFontSize).toBeGreaterThanOrEqual(12);
  expect(await page.evaluate(() => document.documentElement.scrollWidth))
    .toBeLessThanOrEqual(1366);

  await page.getByRole("button", { name: "Edit sale 501" }).click();
  await expect(page.getByRole("heading", { name: "Edit sale" })).toBeVisible();
  await expect(page.getByLabel("Description")).toHaveValue(sale.description);
  await expect(page.getByLabel("Discount")).toHaveValue("0.00");
  const originalDateTime = await page.evaluate((value) => {
    const date = new Date(value);
    const pad = (part: number) => String(part).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }, sale.created_at);
  await expect(page.getByLabel("Sale Date & Time")).toHaveValue(originalDateTime);
  await page.getByLabel("Description").fill("Description updated and persisted");
  await page.getByRole("button", { name: "Save changes" }).click();
  expect(patchRequests).toHaveLength(1);
  expect(Object.prototype.hasOwnProperty.call(patchRequests[0], "created_at")).toBe(false);
  await expect(row.locator("time")).toHaveText(originalDisplay ?? "");

  await page.reload({ waitUntil: "domcontentloaded" });
  const reloadedRow = page.getByRole("row").filter({ hasText: "501" });
  await expect(reloadedRow.locator("time")).toHaveText(originalDisplay ?? "");
  await page.getByRole("button", { name: "Edit sale 501" }).click();
  await expect(page.getByLabel("Description")).toHaveValue(
    "Description updated and persisted",
  );

  await page.getByLabel("Sale Date & Time").fill("2026-11-16T17:30");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect.poll(() => patchRequests).toHaveLength(2);
  expect(patchRequests[1].created_at).toBe("2026-11-16T12:00:00.000Z");
  const updatedDisplay = await page.evaluate(() => new Intl.DateTimeFormat(
    "en-IN",
    { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata" },
  ).format(new Date("2026-11-16T12:00:00Z")));
  await expect(reloadedRow.locator("time")).toHaveText(updatedDisplay);

  await page.reload({ waitUntil: "domcontentloaded" });
  const persistedRow = page.getByRole("row").filter({ hasText: "501" });
  await expect(persistedRow.locator("time")).toHaveText(updatedDisplay);

  page.on("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Delete sale 501" }).click();
  await expect(page.getByRole("table").getByText("No sales available")).toBeVisible();
});
