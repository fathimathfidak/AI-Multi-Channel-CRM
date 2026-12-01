import { expect, test } from "@playwright/test";

const apiOrigin = "http://127.0.0.1:8001";
const frontendOrigin = "http://127.0.0.1:3187";
const corsHeaders = {
  "access-control-allow-origin": frontendOrigin,
  "access-control-allow-methods": "GET, PUT, DELETE, POST, OPTIONS",
  "access-control-allow-headers": "Authorization, Content-Type",
};

const product = {
  product_id: 14,
  product_name: `Toyota Fortuner ${"ExtraLongProductName".repeat(4)}`,
  product_code: "VH003",
  product_description: `A long product description ${"with wrapable text ".repeat(8)}`,
  image_path: "/admin/products/images/test.png",
  cost_price: "420000.00",
  selling_price: "850000.00",
  tax_percentage: "18",
  discount_percentage: "5",
  status: 1,
  category_id: 7,
  category_title: "SUV",
  created_at: "2026-11-18T10:00:00",
  updated_at: "2026-11-18T10:30:00",
};

async function mockProducts(page: import("@playwright/test").Page) {
  let deleteCount = 0;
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
    if (url.pathname === "/admin/product-categories") {
      return route.fulfill({
        headers: corsHeaders,
        json: { categories: [{ category_id: 7, title: "SUV" }] },
      });
    }
    if (url.pathname === "/admin/settings/integrations/facebook") {
      return route.fulfill({ headers: corsHeaders, json: { accounts: [] } });
    }
    if (url.pathname === "/admin/products" && request.method() === "GET") {
      return route.fulfill({ headers: corsHeaders, json: { products: [product] } });
    }
    if (url.pathname === "/admin/products/14" && request.method() === "GET") {
      return route.fulfill({ headers: corsHeaders, json: { product } });
    }
    if (url.pathname === "/admin/products/14" && request.method() === "DELETE") {
      deleteCount += 1;
      return route.fulfill({ headers: corsHeaders, json: { product_id: 14 } });
    }
    if (url.pathname === "/admin/products/14/publish/facebook") {
      return route.fulfill({ headers: corsHeaders, json: { success: true } });
    }
    if (url.pathname === "/admin/products/14/publish/instagram") {
      return route.fulfill({ headers: corsHeaders, json: { success: true } });
    }
    return route.fulfill({ status: 404, headers: corsHeaders, json: {} });
  });
  return () => deleteCount;
}

for (const width of [1366, 1440]) {
  test(`Admin Products has 9 columns and no desktop overflow at ${width}px`, async ({ page }) => {
    const getDeleteCount = await mockProducts(page);
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/admin/products", { waitUntil: "domcontentloaded" });

    const table = page.getByRole("table");
    await expect(table.getByRole("columnheader")).toHaveText([
      "Image",
      "Product",
      "Description",
      "Cost Price",
      "Sale Price",
      "Tax",
      "Discount",
      "Status",
      "Actions",
    ]);

    const row = table.locator("tbody tr");
    await expect(row.locator("td")).toHaveCount(9);
    await expect(row.locator("td").nth(1)).toContainText(product.product_name);
    await expect(row.locator("td").nth(1)).toContainText("Code: VH003");
    await expect(row.locator("td").nth(1)).toContainText("Category: SUV");
    await expect(row.locator("td").nth(1).locator("strong")).toBeVisible();
    await expect(row.locator("td").nth(2)).toHaveCSS("white-space", "normal");
    await expect(row.locator("td").nth(2)).not.toContainText("...");

    await expect(row.getByRole("button", { name: `Edit ${product.product_name}` })).toHaveCount(1);
    await expect(row.getByRole("button", { name: `Delete ${product.product_name}` })).toHaveCount(1);
    await expect(row.getByRole("button", { name: /Publish/ })).toHaveCount(0);

    const tableMetrics = await table.evaluate((element) => ({
      clientWidth: element.clientWidth,
      scrollWidth: element.scrollWidth,
    }));
    expect(tableMetrics.scrollWidth).toBeLessThanOrEqual(tableMetrics.clientWidth);
    expect(await page.evaluate(() => document.documentElement.scrollWidth))
      .toBeLessThanOrEqual(width);

    await row.getByRole("button", { name: `Edit ${product.product_name}` }).click();
    await expect(page.getByRole("heading", { name: "Edit Product" })).toBeVisible();
    await expect(page.getByLabel("Product Name")).toHaveValue(product.product_name);
    await expect(page.getByLabel("Product Code")).toHaveValue(product.product_code);
    await expect(page.getByLabel("Category")).toHaveValue("7");
    await expect(page.getByLabel("Product Description")).toHaveValue(product.product_description);
    await expect(page.getByLabel("Cost Price")).toHaveValue(product.cost_price);
    await expect(page.getByLabel("Selling Price")).toHaveValue(product.selling_price);
    await page.getByRole("button", { name: "Cancel" }).click();

    let confirmation = "";
    page.once("dialog", async (dialog) => {
      confirmation = dialog.message();
      await dialog.accept();
    });
    await row.getByRole("button", { name: `Delete ${product.product_name}` }).click();
    expect(confirmation).toBe("Delete this product? This action cannot be undone.");
    expect(getDeleteCount()).toBe(1);
  });
}

test("Admin Products remains usable on mobile", async ({ page }) => {
  await mockProducts(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/admin/products", { waitUntil: "domcontentloaded" });

  const table = page.getByRole("table");
  await expect(table.getByRole("columnheader")).toHaveCount(9);
  await expect(table.locator("tbody tr")).toContainText(product.product_name);
  await expect(table.locator("tbody tr").locator("td").nth(4)).toContainText("850000.00");
});
