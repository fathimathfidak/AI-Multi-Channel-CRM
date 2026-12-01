import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

const apiOrigin = "http://127.0.0.1:8001";
const frontendOrigin = "http://127.0.0.1:3187";
const corsHeaders = {
  "access-control-allow-origin": frontendOrigin,
  "access-control-allow-methods": "GET, DELETE, OPTIONS",
  "access-control-allow-headers": "Authorization, Content-Type",
};

const task = {
  task_id: 91,
  assigned_to: [22],
  assigned_to_name: `Aisha ${"Long Assigned Person ".repeat(3)}`,
  title: `Quarterly customer follow-up ${"with account stakeholders ".repeat(3)}`,
  task_type_name: "Customer follow-up",
  priority_name: "High",
  status: 0,
  created_at: "2026-11-18T10:00:00",
};

async function mockTaskApi(
  page: Page,
  role: "admin" | "business-manager",
  deleteStatus = 204,
) {
  let deleteCount = 0;
  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin !== apiOrigin) return route.continue();
    if (request.method() === "OPTIONS") {
      return route.fulfill({ status: 204, headers: corsHeaders });
    }

    if (role === "admin" && url.pathname === "/admin/me") {
      return route.fulfill({
        headers: corsHeaders,
        json: { user: { first_name: "Test", last_name: "Admin", user_type_id: 1 } },
      });
    }
    if (role === "business-manager" && url.pathname === "/staff/business-manager/me") {
      return route.fulfill({
        headers: corsHeaders,
        json: {
          user: {
            user_id: 20,
            first_name: "Test",
            last_name: "Manager",
            user_type_id: 2,
            status: 1,
          },
        },
      });
    }

    const taskPath = role === "admin" ? "/admin/tasks" : "/business-manager/tasks";
    if (url.pathname === taskPath && request.method() === "GET") {
      return route.fulfill({ headers: corsHeaders, json: { tasks: [task] } });
    }
    if (url.pathname === `${taskPath}/${task.task_id}` && request.method() === "DELETE") {
      deleteCount += 1;
      if (deleteStatus !== 204) {
        return route.fulfill({
          status: deleteStatus,
          headers: corsHeaders,
          json: { detail: "Task deletion failed." },
        });
      }
      return route.fulfill({ status: 204, headers: corsHeaders });
    }
    return route.fulfill({ status: 404, headers: corsHeaders, json: {} });
  });
  return () => deleteCount;
}

test("Admin Tasks keeps its columns, fits desktop, wraps text, and deletes with confirmation", async ({
  page,
}) => {
  await page.addInitScript(() => {
    window.sessionStorage.setItem("access_token", "synthetic-admin-session");
  });
  const deleteCount = await mockTaskApi(page, "admin");
  await page.goto("/admin/tasks", { waitUntil: "domcontentloaded" });

  const table = page.getByRole("table");
  await expect(table.getByRole("columnheader")).toHaveText([
    "TASK",
    "ASSIGNED TO",
    "TASK TYPE",
    "PRIORITY",
    "STATUS",
    "CREATED AT",
    "ACTIONS",
  ]);
  const row = table.locator("tbody tr");
  await expect(row.locator("td")).toHaveCount(7);
  await expect(row).toContainText(task.title);
  await expect(row).toContainText(task.assigned_to_name);
  await expect(row.locator("td").nth(0)).toHaveCSS("white-space", "normal");
  await expect(row.getByRole("link", { name: `Edit task: ${task.title}` })).toHaveText("");
  await expect(row.getByRole("button", { name: `Delete task: ${task.title}` })).toHaveText("");

  const tableMetrics = await page.getByRole("region", { name: "Admin Tasks table" })
    .evaluate((element) => ({
      clientWidth: element.clientWidth,
      scrollWidth: element.scrollWidth,
    }));
  if ((await page.evaluate(() => window.innerWidth)) > 900) {
    expect(tableMetrics.scrollWidth).toBeLessThanOrEqual(tableMetrics.clientWidth);
  } else {
    expect(tableMetrics.scrollWidth).toBeGreaterThan(tableMetrics.clientWidth);
  }

  let confirmation = "";
  page.once("dialog", async (dialog) => {
    confirmation = dialog.message();
    await dialog.accept();
  });
  await row.getByRole("button", { name: `Delete task: ${task.title}` }).click();
  expect(confirmation).toBe(`Delete "${task.title}" and its assignment notifications?`);
  await expect(table.getByText("No tasks available")).toBeVisible();
  await expect(page.getByRole("status")).toHaveText("Task deleted successfully.");
  expect(deleteCount()).toBe(1);
});

test("Business Manager Tasks keeps its columns, fits desktop, wraps text, and deletes with confirmation", async ({
  page,
}) => {
  await page.addInitScript(() => {
    window.sessionStorage.setItem("access_token", "synthetic-manager-session");
  });
  const deleteCount = await mockTaskApi(page, "business-manager");
  await page.goto("/business-manager/tasks", { waitUntil: "domcontentloaded" });

  const table = page.getByRole("region", { name: "Business Manager Tasks table" });
  await expect(table.locator(".staff-task-list-header span")).toHaveText([
    "Task",
    "Assigned To",
    "Type",
    "Priority",
    "Status",
    "Created At",
    "Actions",
  ]);
  const row = table.locator(".staff-task-row");
  await expect(row.locator(":scope > *")).toHaveCount(7);
  await expect(row).toContainText(task.title);
  await expect(row).toContainText(task.assigned_to_name);
  await expect(row.locator(":scope > strong")).toHaveCSS("white-space", "normal");
  await expect(row.getByRole("link", { name: `Edit task: ${task.title}` })).toHaveText("");
  await expect(row.getByRole("button", { name: `Delete task: ${task.title}` })).toHaveText("");

  const tableMetrics = await table.evaluate((element) => ({
    clientWidth: element.clientWidth,
    scrollWidth: element.scrollWidth,
  }));
  if ((await page.evaluate(() => window.innerWidth)) > 900) {
    expect(tableMetrics.scrollWidth).toBeLessThanOrEqual(tableMetrics.clientWidth);
  } else {
    expect(tableMetrics.scrollWidth).toBeGreaterThan(tableMetrics.clientWidth);
  }

  let confirmation = "";
  page.once("dialog", async (dialog) => {
    confirmation = dialog.message();
    await dialog.accept();
  });
  await row.getByRole("button", { name: `Delete task: ${task.title}` }).click();
  expect(confirmation).toBe(`Delete "${task.title}" and its assignment notifications?`);
  await expect(table.getByText("No tasks created yet.")).toBeVisible();
  await expect(page.getByRole("status")).toHaveText("Task deleted successfully.");
  expect(deleteCount()).toBe(1);
});

test("both task tables preserve the row and show feedback when deletion fails", async ({
  page,
}) => {
  await page.addInitScript(() => {
    window.sessionStorage.setItem("access_token", "synthetic-task-session");
  });

  for (const role of ["admin", "business-manager"] as const) {
    const deleteCount = await mockTaskApi(page, role, 500);
    await page.goto(role === "admin" ? "/admin/tasks" : "/business-manager/tasks", {
      waitUntil: "domcontentloaded",
    });
    const table = page.getByRole("region", {
      name: role === "admin" ? "Admin Tasks table" : "Business Manager Tasks table",
    });
    const row = role === "admin"
      ? page.getByRole("table").locator("tbody tr")
      : table.locator(".staff-task-row");

    let confirmation = "";
    page.once("dialog", async (dialog) => {
      confirmation = dialog.message();
      await dialog.accept();
    });
    await row.getByRole("button", { name: `Delete task: ${task.title}` }).click();
    expect(confirmation).toBe(`Delete "${task.title}" and its assignment notifications?`);
    await expect(page.locator(role === "admin" ? ".form-error" : ".staff-error")).toHaveText(
      "The task could not be deleted. Please try again.",
    );
    await expect(row).toBeVisible();
    expect(deleteCount()).toBe(1);
    await page.unrouteAll();
  }
});
