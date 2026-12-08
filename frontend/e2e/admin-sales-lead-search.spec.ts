import { expect, test } from "@playwright/test";

const apiOrigin = "http://127.0.0.1:8001";
const frontendOrigin = "http://127.0.0.1:3187";
const corsHeaders = {
  "access-control-allow-origin": frontendOrigin,
  "access-control-allow-methods": "GET, POST, OPTIONS",
  "access-control-allow-headers": "Authorization, Content-Type",
};

test("Admin Sale searchable dropdowns filter names and preserve selected IDs", async ({
  page,
}) => {
  const createRequests: Array<Record<string, unknown>> = [];
  const sales: Array<Record<string, unknown>> = [];
  await page.addInitScript(() => {
    window.sessionStorage.setItem("access_token", "synthetic-sales-search-session");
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
        json: { user: { first_name: "Test", last_name: "Admin", user_type_id: 1 } },
      });
    }
    if (url.pathname === "/admin/sales/options") {
      return route.fulfill({
        headers: corsHeaders,
        json: {
          products: [
            { id: 14, label: "Desk Lamp" },
            { id: 15, label: "Floor Fan" },
          ],
          leads: [
            { id: 42, name: "Asha Patel", company: "Asha Labs" },
            { id: 43, name: "Morgan Lee", company: "Asha Labs" },
          ],
          sale_statuses: [{ id: 2, label: "confirmed" }],
          payment_statuses: [{ id: 3, label: "paid" }],
        },
      });
    }
    if (url.pathname === "/admin/sales/pipeline") {
      return route.fulfill({
        headers: corsHeaders,
        json: {
          total_leads: 2,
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
      sales.push({
        sale_id: 701,
        product_id: "14",
        product_name: "Desk Lamp",
        cost_price: "42.50",
        lead_id: String(body.lead_id),
        invoice_id: "INV-701",
        sale_price: String(body.sale_price),
        sale_paid: "",
        sale_due: "",
        sale_tax: "",
        sale_discount: "",
        sale_status: String(body.sale_status),
        payment_status: String(body.payment_status),
        payment_method: "",
        description: "",
        created_at: String(body.created_at),
        created_by: "Test Admin",
      });
      return route.fulfill({
        status: 201,
        headers: corsHeaders,
        json: { sale_id: 701, invoice_id: "INV-701" },
      });
    }
    if (url.pathname === "/admin/sales") {
      return route.fulfill({ headers: corsHeaders, json: { sales } });
    }
    return route.fulfill({ status: 404, headers: corsHeaders, json: {} });
  });

  await page.goto("/admin/sales", { waitUntil: "domcontentloaded" });
  const addSaleButton = page.getByRole("button", { name: "+ Add Sale" });
  await addSaleButton.scrollIntoViewIfNeeded();
  await addSaleButton.click();

  const leadTrigger = page.getByTestId("sales-lead-trigger");
  const leadSearch = page.getByTestId("sales-lead-search");
  await page.getByLabel("Sale Price").fill("125.00");
  await page.locator("form.sales-form").getByRole("button", { name: "Add Sale" }).click();
  await expect(page.getByText("Select a lead.")).toBeVisible();
  await expect(page.getByText("Select a product.")).toBeVisible();

  await expect(leadSearch).toHaveCount(0);
  await leadTrigger.click();
  await leadSearch.fill("Labs");
  await expect(page.getByTestId("sales-lead-empty")).toHaveText(
    "No leads match that name.",
  );
  await leadSearch.fill("aShA");
  await expect(page.getByTestId("sales-lead-option-42")).toBeVisible();
  await expect(page.getByTestId("sales-lead-option-43")).toHaveCount(0);
  await page.getByTestId("sales-lead-option-42").click();
  await expect(leadSearch).toHaveCount(0);
  await expect(leadTrigger).toHaveAttribute("data-selected-value", "42");

  const productTrigger = page.getByTestId("sales-product-trigger");
  const productSearch = page.getByTestId("sales-product-search");
  await expect(productSearch).toHaveCount(0);
  await productTrigger.click();
  await productSearch.fill("projector");
  await expect(page.getByTestId("sales-product-empty")).toHaveText(
    "No products match that name.",
  );
  await productSearch.fill("lAmP");
  await expect(page.getByTestId("sales-product-option-14")).toBeVisible();
  await expect(page.getByTestId("sales-product-option-15")).toHaveCount(0);
  await page.getByTestId("sales-product-option-14").click();
  await expect(productSearch).toHaveCount(0);
  await expect(productTrigger).toHaveAttribute("data-selected-value", "14");

  await expect(page.getByText("Select a lead.")).toHaveCount(0);
  await expect(page.getByText("Select a product.")).toHaveCount(0);
  await page.getByLabel("Sale Status").selectOption("2");
  await page.getByLabel("Payment Status").selectOption("3");
  await page.getByRole("button", { name: "Add Sale" }).click();

  expect(createRequests).toHaveLength(1);
  expect(createRequests[0].lead_id).toBe(42);
  expect(createRequests[0].product_id).toBe(14);
  await expect(page.getByRole("row").filter({ hasText: "701" })).toBeVisible();

  await page.getByRole("button", { name: "Edit sale 701" }).click();
  const editLeadTrigger = page.getByTestId("sales-lead-trigger");
  await editLeadTrigger.click();
  await page.getByTestId("sales-lead-search").fill("Morgan");
  await expect(page.getByTestId("sales-lead-option-43")).toBeVisible();
  await page.getByTestId("sales-lead-option-43").click();
  await expect(editLeadTrigger).toHaveAttribute("data-selected-value", "43");

  const editProductTrigger = page.getByTestId("sales-product-trigger");
  await editProductTrigger.click();
  await page.getByTestId("sales-product-search").fill("Fan");
  await expect(page.getByTestId("sales-product-option-15")).toBeVisible();
  await page.getByTestId("sales-product-option-15").click();
  await expect(editProductTrigger).toHaveAttribute("data-selected-value", "15");
  await page.getByRole("button", { name: "Cancel" }).click();
});
