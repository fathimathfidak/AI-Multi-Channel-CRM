import { expect, test, type Page, type Route } from "@playwright/test";

const apiOrigin = "http://127.0.0.1:8001";
const frontendOrigin = "http://127.0.0.1:3187";
const corsHeaders = {
  "access-control-allow-origin": frontendOrigin,
  "access-control-allow-methods": "GET, POST, OPTIONS",
  "access-control-allow-headers": "Authorization, Content-Type",
};

const options = {
  products: [{ id: 14, label: "Desk Lamp" }],
  leads: [{ id: 42, name: "Jamie Smith", company: "Example Company" }],
  sale_statuses: [{ id: 2, label: "confirmed" }],
  payment_statuses: [{ id: 3, label: "paid" }],
};

function saleRecord(saleId: number, createdAt: string, standardized = true) {
  return {
    sale_id: saleId,
    product_id: "14",
    product_name: "Desk Lamp",
    cost_price: "42.50",
    lead_id: "42",
    invoice_id: `INV-IST-${saleId}`,
    sale_price: "125.00",
    sale_paid: "125.00",
    sale_due: "0.00",
    sale_tax: "0.00",
    sale_discount: "0.00",
    sale_status: "2",
    payment_status: "3",
    payment_method: "Card",
    description: "IST sale date test",
    created_at: createdAt,
    created_by: "Test Admin",
    timestamp_metadata: standardized ? { created_at: "utc-v1" } : {},
  };
}

async function installApi(page: Page) {
  const createRequests: Array<Record<string, unknown>> = [];
  const sales: ReturnType<typeof saleRecord>[] = [
    saleRecord(599, "2026-11-18T10:00:00", false),
  ];
  await page.addInitScript(() => {
    window.sessionStorage.setItem("access_token", "synthetic-sale-date-session");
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
        json: { user: { first_name: "Test", last_name: "Admin", user_type_id: 1 } },
      });
    }
    if (url.pathname === "/admin/sales/options") {
      return route.fulfill({ headers: corsHeaders, json: options });
    }
    if (url.pathname === "/admin/sales/pipeline") {
      return route.fulfill({
        headers: corsHeaders,
        json: {
          total_leads: 1,
          draft_sales: 0,
          confirmed_sales: sales.length,
          completed_sales: 0,
          cancelled_sales: 0,
        },
      });
    }
    if (url.pathname === "/admin/sales" && request.method() === "POST") {
      const body = request.postDataJSON() as Record<string, unknown>;
      createRequests.push(body);
      const saleId = 600 + createRequests.length;
      const createdAt = String(body.created_at).replace(/Z$/, "");
      sales.push(saleRecord(saleId, createdAt));
      return route.fulfill({
        status: 201,
        headers: corsHeaders,
        json: {
          sale_id: saleId,
          invoice_id: `INV-IST-${saleId}`,
          created_at: createdAt,
          timestamp_metadata: { created_at: "utc-v1" },
        },
      });
    }
    if (url.pathname === "/admin/sales") {
      return route.fulfill({ headers: corsHeaders, json: { sales } });
    }
    if (url.pathname === "/admin/company-reports/monthly-sales") {
      return route.fulfill({
        headers: corsHeaders,
        json: {
          sales: sales.map((item) => ({
            sale_id: item.sale_id,
            product_name: item.product_name,
            sale_source: "WhatsApp",
            sale_price: item.sale_price,
            sale_discount: item.sale_discount,
            sale_paid: item.sale_paid,
            created_at: item.created_at,
            sale_status: "Confirmed",
            payment_status: "Paid",
            timestamp_metadata: item.timestamp_metadata,
          })),
        },
      });
    }
    return route.fulfill({ status: 404, headers: corsHeaders, json: {} });
  });
  return { createRequests, sales };
}

async function selectSearchableSaleOption(
  page: Page,
  field: "sales-lead" | "sales-product",
  search: string,
  optionId: number,
) {
  await page.getByTestId(`${field}-trigger`).click();
  await page.getByTestId(`${field}-search`).fill(search);
  await page.getByTestId(`${field}-option-${optionId}`).click();
}

for (const timezoneId of ["Asia/Kolkata", "UTC", "America/Los_Angeles"]) {
  test.describe(`Admin sale date-time in ${timezoneId}`, () => {
    test.use({ timezoneId });

    test("defaults to current IST and preserves selected today and past sale times", async ({ page }) => {
      await page.clock.install({ time: new Date("2026-11-30T08:04:00.000Z") });
      const { createRequests, sales } = await installApi(page);
      await page.goto("/admin/sales", { waitUntil: "domcontentloaded" });
      const legacyRow = page.getByRole("row").filter({ hasText: "599" });
      const legacyDisplay = await legacyRow.locator("time").textContent();
      expect(legacyDisplay).toBeTruthy();
      await expect(legacyRow.locator("time")).toHaveText(legacyDisplay ?? "");

      await page.getByRole("button", { name: "+ Add Sale" }).click();
      const form = page.locator("form.sales-form");
      const saleDateInput = page.getByLabel("Sale Date & Time");
      await expect(saleDateInput).toHaveValue("2026-11-30T13:34");
      await selectSearchableSaleOption(page, "sales-lead", "Jamie", 42);
      await selectSearchableSaleOption(page, "sales-product", "Desk", 14);
      await form.getByLabel("Sale Price").fill("125");
      await form.getByLabel("Sale Status").selectOption("2");
      await form.getByLabel("Payment Status").selectOption("3");
      await form.getByRole("button", { name: "Add Sale" }).click();

      expect(createRequests[0].created_at).toBe("2026-11-30T08:04:00.000Z");
      const todayExpected = await page.evaluate(() => new Intl.DateTimeFormat(
        "en-IN",
        { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata" },
      ).format(new Date("2026-11-30T08:04:00.000Z")));
      const todayRow = page.getByRole("row").filter({ hasText: "601" });
      await expect(todayRow.locator("time")).toHaveText(todayExpected);
      await expect(legacyRow.locator("time")).toHaveText(legacyDisplay ?? "");

      await page.getByRole("button", { name: "+ Add Sale" }).click();
      const pastForm = page.locator("form.sales-form");
      await selectSearchableSaleOption(page, "sales-lead", "Jamie", 42);
      await selectSearchableSaleOption(page, "sales-product", "Desk", 14);
      await pastForm.getByLabel("Sale Price").fill("250");
      await pastForm.getByLabel("Sale Status").selectOption("2");
      await pastForm.getByLabel("Payment Status").selectOption("3");
      await pastForm.getByLabel("Sale Date & Time").fill("2026-11-28T15:45");
      await pastForm.getByRole("button", { name: "Add Sale" }).click();

      expect(createRequests[1].created_at).toBe("2026-11-28T10:15:00.000Z");
      const pastExpected = await page.evaluate(() => new Intl.DateTimeFormat(
        "en-IN",
        { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata" },
      ).format(new Date("2026-11-28T10:15:00.000Z")));
      const pastRow = page.locator("tr").filter({ hasText: "INV-IST-602" });
      await expect(pastRow.locator("time")).toHaveText(pastExpected);

      await page.goto("/admin/payments", { waitUntil: "domcontentloaded" });
      await page.getByLabel("From date").fill("2026-11-28");
      await page.getByLabel("To date").fill("2026-11-28");
      const paymentRow = page.getByRole("row").filter({ hasText: "INV-IST-602" });
      await expect(paymentRow).toContainText(pastExpected);
      await expect(page.getByRole("row").filter({ hasText: "INV-IST-601" })).toHaveCount(0);

      await page.goto("/admin/company-reports", { waitUntil: "domcontentloaded" });
      const reportPastRow = page.getByRole("row").filter({ hasText: "602" });
      const reportTodayRow = page.getByRole("row").filter({ hasText: "601" });
      const reportLegacyRow = page.getByRole("row").filter({ hasText: "599" });
      await expect(reportPastRow.locator("td").nth(6)).toContainText(pastExpected);
      await expect(reportTodayRow.locator("td").nth(6)).toContainText(todayExpected);
      await expect(reportLegacyRow.locator("td").nth(6)).toHaveText("18/11/2026");
      expect(sales).toHaveLength(3);
    });
  });
}
