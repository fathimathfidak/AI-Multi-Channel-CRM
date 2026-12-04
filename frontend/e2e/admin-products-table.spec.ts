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

const facebookPage = {
  social_account_id: 42,
  platform: "Facebook",
  external_account_id_masked: "****7890",
  username: "Test Facebook Page",
  account_type: "Page",
  status: 1,
};

type MockOptions = {
  products?: Array<Omit<typeof product, "image_path"> & { image_path: string | null }>;
  publishStatus?: number;
  holdFacebookPublish?: boolean;
};

async function mockProducts(
  page: import("@playwright/test").Page,
  options: MockOptions = {},
) {
  let deleteCount = 0;
  let facebookPublishCount = 0;
  let socialMediaPostsRefreshCount = 0;
  let facebookPublishBody: unknown = null;
  let releaseFacebookPublish: (() => void) | null = null;
  const facebookPublishGate = options.holdFacebookPublish
    ? new Promise<void>((resolve) => {
        releaseFacebookPublish = resolve;
      })
    : null;
  const products = options.products ?? [product];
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
      return route.fulfill({
        headers: corsHeaders,
        json: { accounts: [facebookPage] },
      });
    }
    if (url.pathname === "/admin/products" && request.method() === "GET") {
      return route.fulfill({ headers: corsHeaders, json: { products } });
    }
    if (url.pathname === "/admin/products/14" && request.method() === "GET") {
      return route.fulfill({ headers: corsHeaders, json: { product } });
    }
    if (url.pathname === "/admin/products/14" && request.method() === "DELETE") {
      deleteCount += 1;
      return route.fulfill({ headers: corsHeaders, json: { product_id: 14 } });
    }
    if (url.pathname === "/admin/social-media-posts" && request.method() === "GET") {
      socialMediaPostsRefreshCount += 1;
      return route.fulfill({
        headers: corsHeaders,
        json: {
          social_media_posts: [{
            product_id: product.product_id,
            platform: "Facebook",
            external_post_id: "123456789_555",
            status: 1,
          }],
        },
      });
    }
    if (
      url.pathname === "/admin/products/14/publish/facebook"
      && request.method() === "POST"
    ) {
      facebookPublishCount += 1;
      facebookPublishBody = request.postDataJSON();
      if (facebookPublishGate) await facebookPublishGate;
      if (options.publishStatus && options.publishStatus >= 400) {
        return route.fulfill({
          status: options.publishStatus,
          headers: corsHeaders,
          json: { detail: "Mock Facebook publishing error." },
        });
      }
      return route.fulfill({
        headers: corsHeaders,
        json: { success: true, external_post_id: "123456789_555" },
      });
    }
    if (url.pathname === "/admin/products/14/publish/instagram") {
      return route.fulfill({ headers: corsHeaders, json: { success: true } });
    }
    return route.fulfill({ status: 404, headers: corsHeaders, json: {} });
  });
  return {
    getDeleteCount: () => deleteCount,
    getFacebookPublishCount: () => facebookPublishCount,
    getSocialMediaPostsRefreshCount: () => socialMediaPostsRefreshCount,
    getFacebookPublishBody: () => facebookPublishBody,
    releaseFacebookPublish: () => releaseFacebookPublish?.(),
  };
}

for (const width of [1366, 1440]) {
  test(`Admin Products has 9 columns and no desktop overflow at ${width}px`, async ({ page }) => {
    const mocks = await mockProducts(page);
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
    await expect(row.getByRole("button", { name: "Publish to Facebook" })).toHaveCount(1);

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
    expect(mocks.getDeleteCount()).toBe(1);
  });
}

test("Facebook publishing confirms the selected Page and refreshes its active mapping", async ({ page }) => {
  const mocks = await mockProducts(page, { holdFacebookPublish: true });
  await page.goto("/admin/products", { waitUntil: "domcontentloaded" });
  await page.getByLabel("Target Facebook Page").selectOption(String(facebookPage.social_account_id));

  let confirmation = "";
  page.once("dialog", async (dialog) => {
    confirmation = dialog.message();
    await dialog.accept();
  });

  const publishRequest = page.waitForRequest(
    (request) => request.url().endsWith("/admin/products/14/publish/facebook"),
  );
  await page.getByRole("button", { name: "Publish to Facebook" }).click();
  const request = await publishRequest;

  expect(confirmation).toContain(product.product_name);
  expect(confirmation).toContain(facebookPage.username);
  expect(request.postDataJSON()).toEqual({
    social_account_id: facebookPage.social_account_id,
  });
  await expect(page.getByRole("button", { name: "Publishing..." })).toBeDisabled();
  await page.getByRole("button", { name: "Publishing..." }).dispatchEvent("click");
  expect(mocks.getFacebookPublishCount()).toBe(1);
  mocks.releaseFacebookPublish();

  await expect(page.getByRole("status")).toContainText(
    "Active Social Media Post mapping refreshed (Post ID: 123456789_555).",
  );
  expect(mocks.getSocialMediaPostsRefreshCount()).toBe(1);
});

test("Facebook publishing does not send a request when confirmation is cancelled", async ({ page }) => {
  const mocks = await mockProducts(page);
  await page.goto("/admin/products", { waitUntil: "domcontentloaded" });

  page.once("dialog", async (dialog) => dialog.dismiss());
  await page.getByRole("button", { name: "Publish to Facebook" }).click();

  expect(mocks.getFacebookPublishCount()).toBe(0);
  expect(mocks.getSocialMediaPostsRefreshCount()).toBe(0);
});

test("Facebook publishing shows API errors without refreshing mappings", async ({ page }) => {
  const mocks = await mockProducts(page, { publishStatus: 502 });
  await page.goto("/admin/products", { waitUntil: "domcontentloaded" });

  page.once("dialog", async (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Publish to Facebook" }).click();

  await expect(page.locator("p[role='alert']")).toContainText("Mock Facebook publishing error.");
  expect(mocks.getFacebookPublishCount()).toBe(1);
  expect(mocks.getSocialMediaPostsRefreshCount()).toBe(0);
});

test("Facebook publish action is limited to active products with images", async ({ page }) => {
  const noImageProduct = {
    ...product,
    product_id: 15,
    product_name: "No image product",
    image_path: null,
  };
  const inactiveProduct = {
    ...product,
    product_id: 16,
    product_name: "Inactive product",
    status: 2,
  };
  await mockProducts(page, { products: [product, noImageProduct, inactiveProduct] });
  await page.goto("/admin/products", { waitUntil: "domcontentloaded" });

  const rows = page.getByRole("table").locator("tbody tr");
  await expect(rows.nth(0).getByRole("button", { name: "Publish to Facebook" })).toHaveCount(1);
  await expect(rows.nth(1).getByRole("button", { name: "Publish to Facebook" })).toHaveCount(0);
  await expect(rows.nth(2).getByRole("button", { name: "Publish to Facebook" })).toHaveCount(0);
});

test("Admin Products remains usable on mobile", async ({ page }) => {
  await mockProducts(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/admin/products", { waitUntil: "domcontentloaded" });

  const table = page.getByRole("table");
  await expect(table.getByRole("columnheader")).toHaveCount(9);
  await expect(table.locator("tbody tr")).toContainText(product.product_name);
  await expect(table.locator("tbody tr").locator("td").nth(4)).toContainText("850000.00");
});
