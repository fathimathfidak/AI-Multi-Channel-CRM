import { expect, test } from "@playwright/test";

const apiOrigin = "http://127.0.0.1:8001";
const frontendOrigin = "http://127.0.0.1:3187";
const corsHeaders = {
  "access-control-allow-origin": frontendOrigin,
  "access-control-allow-methods": "GET, POST, PUT, DELETE, OPTIONS",
  "access-control-allow-headers": "Authorization, Content-Type",
};

const post = {
  social_post_id: 77,
  product_id: 14,
  product_name: "Toyota Fortuner Premium Long Wheelbase Product",
  platform: "Facebook",
  external_post_id: "POST-Long-External-Identifier-2026",
  post_title: "A very long post title that must wrap naturally within the Post Title column",
  post_url: "https://example.com/social/posts/a/very/long/post/url/for/readability",
  status: 1,
};

async function mockPosts(page: import("@playwright/test").Page) {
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
    if (url.pathname === "/admin/social-media-posts" && request.method() === "GET") {
      return route.fulfill({
        headers: corsHeaders,
        json: { social_media_posts: [post] },
      });
    }
    if (url.pathname === "/admin/products" && request.method() === "GET") {
      return route.fulfill({
        headers: corsHeaders,
        json: { products: [{ product_id: 14, product_name: post.product_name }] },
      });
    }
    if (url.pathname === "/admin/social-media-posts/77" && request.method() === "GET") {
      return route.fulfill({
        headers: corsHeaders,
        json: { social_media_post: post },
      });
    }
    if (url.pathname === "/admin/social-media-posts/77" && request.method() === "DELETE") {
      deleteCount += 1;
      return route.fulfill({ headers: corsHeaders, json: { social_post_id: 77 } });
    }
    return route.fulfill({ status: 404, headers: corsHeaders, json: {} });
  });
  return () => deleteCount;
}

for (const width of [1366, 1440]) {
  test(`Social Media Posts fits desktop and wraps content at ${width}px`, async ({ page }) => {
    const getDeleteCount = await mockPosts(page);
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/admin/social-media-posts", { waitUntil: "domcontentloaded" });

    const region = page.getByRole("region", { name: "Social Media Posts table" });
    const table = region.getByRole("table");
    await expect(table.getByRole("columnheader")).toHaveText([
      "Product",
      "Platform",
      "Post ID",
      "Post Title",
      "Post URL",
      "Status",
      "Actions",
    ]);
    const row = table.locator("tbody tr");
    await expect(row.locator("td")).toHaveCount(7);
    await expect(row.locator("td").nth(0)).toContainText(post.product_name);
    await expect(row.locator("td").nth(0)).toHaveCSS("font-weight", "700");
    await expect(row.locator("td").nth(0)).toHaveCSS("white-space", "normal");
    await expect(row.locator("td").nth(3)).toContainText(post.post_title);
    await expect(row.locator("td").nth(4).getByRole("link")).toHaveAttribute("href", post.post_url);

    await expect(row.getByRole("button", { name: `Edit ${post.platform} post ${post.external_post_id}` })).toHaveCount(1);
    await expect(row.getByRole("button", { name: `Delete ${post.platform} post ${post.external_post_id}` })).toHaveCount(1);
    await expect(row.locator("button")).toHaveText(["", ""]);

    const metrics = await region.evaluate((element) => ({
      clientWidth: element.clientWidth,
      scrollWidth: element.scrollWidth,
      scrollHeight: element.scrollHeight,
      clientHeight: element.clientHeight,
      tableClientWidth: element.querySelector("table")!.clientWidth,
      tableScrollWidth: element.querySelector("table")!.scrollWidth,
    }));
    expect(metrics.scrollWidth).toBeLessThanOrEqual(metrics.clientWidth);
    expect(metrics.tableScrollWidth).toBeLessThanOrEqual(metrics.tableClientWidth);
    expect(metrics.scrollHeight).toBeLessThanOrEqual(metrics.clientHeight);

    await row.getByRole("button", { name: `Edit ${post.platform} post ${post.external_post_id}` }).click();
    await expect(page.getByRole("heading", { name: "Edit Social Media Post" })).toBeVisible();
    await expect(page.getByLabel("Post Title")).toHaveValue(post.post_title);
    await page.getByRole("button", { name: "Cancel" }).click();

    let confirmation = "";
    page.once("dialog", async (dialog) => {
      confirmation = dialog.message();
      await dialog.accept();
    });
    await row.getByRole("button", { name: `Delete ${post.platform} post ${post.external_post_id}` }).click();
    expect(confirmation).toBe(`Delete the ${post.platform} post ${post.external_post_id}?`);
    expect(getDeleteCount()).toBe(1);
  });
}

test("Social Media Posts remains usable on mobile", async ({ page }) => {
  await mockPosts(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/admin/social-media-posts", { waitUntil: "domcontentloaded" });

  const table = page.getByRole("table");
  await expect(table.getByRole("columnheader")).toHaveCount(7);
  await expect(table.locator("tbody tr")).toContainText(post.product_name);
  await expect(table.locator("tbody tr").locator("td").nth(3)).toContainText(post.post_title);
});
