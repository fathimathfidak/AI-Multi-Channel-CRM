import { expect, test, type Locator, type Page } from "@playwright/test";

const apiOrigin = "http://127.0.0.1:8001";
const frontendOrigin = "http://127.0.0.1:3187";
const corsHeaders = {
  "access-control-allow-origin": frontendOrigin,
  "access-control-allow-methods": "GET, OPTIONS",
  "access-control-allow-headers": "Authorization, Content-Type",
};

function leadsPayload(
  page: number,
  leads: Record<string, unknown>[] = [],
  totalCount = 51,
) {
  return {
    leads,
    current_page: page,
    page_size: 50,
    total_count: totalCount,
    total_pages: 2,
    has_next: page < 2,
    has_previous: page > 1,
  };
}

function queryMatches(
  query: Record<string, string>,
  page: string,
  salespersonId?: string,
) {
  return query.page === page
    && query.page_size === "50"
    && query.search === "Jamie Smith"
    && query.market_source_id === "5"
    && query.priority_id === "2"
    && query.from_date === "2026-09-01"
    && query.to_date === "2026-09-30"
    && (salespersonId === undefined || query.salesperson_id === salespersonId);
}

async function filterControlBox(locator: Locator) {
  const box = await locator.boundingBox();
  if (!box) throw new Error("Expected lead filter control to be visible.");
  return box;
}

async function expectAdminWideFilterLayout(page: Page) {
  const search = await filterControlBox(page.getByLabel("Search leads"));
  const source = await filterControlBox(page.getByLabel("Lead source"));
  const priority = await filterControlBox(page.getByLabel("Priority"));
  const fromDate = await filterControlBox(page.getByLabel("From date"));
  const toDate = await filterControlBox(page.getByLabel("To date"));
  const assignment = await filterControlBox(page.getByLabel("Assignment"));
  const clear = await filterControlBox(
    page.getByRole("button", { name: "Clear filters" }),
  );
  const firstRow = [search.y, source.y, priority.y];
  const secondRow = [fromDate.y, toDate.y, assignment.y, clear.y];

  expect(Math.max(...firstRow) - Math.min(...firstRow)).toBeLessThanOrEqual(1);
  expect(Math.max(...secondRow) - Math.min(...secondRow)).toBeLessThanOrEqual(1);
  expect(secondRow[0]).toBeGreaterThan(firstRow[0]);
  expect(search.width).toBeGreaterThanOrEqual(source.width * 2);
  expect(clear.x + clear.width).toBeCloseTo(priority.x + priority.width, 1);
}

test("Admin lead filters combine, paginate, and clear", async ({ page }) => {
  const leadQueries: Record<string, string>[] = [];
  const longCompany = "CompanyNameWithoutSpaces".repeat(4);
  const longEmail = `${"longemailaddresswithoutspaces".repeat(3)}@example.test`;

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
            first_name: "Synthetic",
            last_name: "Admin",
            user_type_id: 1,
          },
        },
      });
    }
    if (url.pathname === "/admin/lead-options") {
      return route.fulfill({
        headers: corsHeaders,
        json: {
          market_sources: [{ market_source_id: 5, name: "WhatsApp" }],
          priorities: [{ priority_id: 2, name: "HOT" }],
          sales_persons: [{
            user_id: 22,
            first_name: "Jamie",
            last_name: "Smith",
          }],
        },
      });
    }
    if (url.pathname === "/admin/leads/501/details" && request.method() === "GET") {
      return route.fulfill({
        headers: corsHeaders,
        json: {
          lead: {
            lead_id: 501,
            name: "Jamie Smith",
            company: longCompany,
            email: longEmail,
            phone: "+15550000001",
            assigned_to_salesperson_id: 22,
            assigned_to_name: "Jamie Smith",
            source: "WhatsApp",
            market_source_id: 5,
            campaign_id: "CAMPAIGN-501",
            location: "Bengaluru",
            priority_id: 2,
            priority: "HOT",
            created_at: "2026-09-15T12:00:00",
            updated_at: "2026-09-16T12:00:00",
          },
          followups: [],
        },
      });
    }
    if (url.pathname === "/admin/leads") {
      const query = Object.fromEntries(url.searchParams.entries());
      leadQueries.push(query);
      return route.fulfill({
        headers: corsHeaders,
        json: leadsPayload(Number(query.page), [
          {
            lead_id: 501,
            name: "Jamie Smith",
            company: longCompany,
            email: longEmail,
            phone: "+15550000001",
            assigned_to_name: "Jamie Smith",
            assigned_to_salesperson_id: 22,
            assigned_to_is_active: true,
            source: "WhatsApp",
            market_source_id: 5,
            message: "Hidden table message",
            campaign_id: "CAMPAIGN-501",
            location: "Bengaluru",
            priority_id: 2,
            priority: "HOT",
            created_at: "2026-09-15T12:00:00",
            updated_at: "2026-09-16T12:00:00",
          },
          {
            lead_id: 502,
            name: "Taylor Lee",
            company: null,
            email: null,
            phone: null,
            assigned_to_name: null,
            assigned_to_salesperson_id: null,
            assigned_to_is_active: null,
            source: null,
            market_source_id: null,
            message: null,
            campaign_id: null,
            location: null,
            priority_id: null,
            priority: null,
            created_at: "2026-09-14T12:00:00",
            updated_at: "2026-09-14T12:00:00",
          },
          {
            lead_id: 503,
            name: "Morgan Case",
            company: null,
            email: null,
            phone: null,
            assigned_to_name: "InactiveSalesPersonWithALongName",
            assigned_to_salesperson_id: 23,
            assigned_to_is_active: false,
            source: "Facebook",
            market_source_id: 5,
            message: null,
            campaign_id: null,
            location: null,
            priority_id: null,
            priority: null,
            created_at: "2026-09-13T12:00:00",
            updated_at: "2026-09-13T12:00:00",
          },
        ], queryMatches(query, query.page, "22") ? 7 : 51),
      });
    }
    return route.fulfill({ headers: corsHeaders, json: {} });
  });

  await page.goto("/admin/leads", { waitUntil: "domcontentloaded" });
  const searchInput = page.getByLabel("Search leads");
  await expect(searchInput).toBeVisible();
  await expect(page.getByText("51 matching leads")).toBeVisible();
  await expect(
    page.getByLabel("Lead source").locator('option[value="5"]'),
  ).toHaveCount(1);
  const viewport = page.viewportSize();
  const table = page.locator(".leads-table");
  await expect(table.locator("tbody tr")).toHaveCount(3);
  await expect(table.getByRole("columnheader")).toHaveCount(8);
  await expect(table.getByRole("columnheader", { name: "ID", exact: true }))
    .toHaveCount(1);
  await expect(table.getByRole("columnheader", { name: "Lead ID", exact: true }))
    .toHaveCount(0);
  await expect(table.getByRole("columnheader", { name: "Messages", exact: true }))
    .toHaveCount(1);
  const priorityHeader = table.getByRole("columnheader", {
    name: "Priority",
    exact: true,
  });
  await expect(priorityHeader).toHaveCount(1);
  await expect.poll(() => priorityHeader.evaluate(
    (element) => element.scrollWidth <= element.clientWidth,
  )).toBe(true);
  for (const hiddenColumn of [
    "Email",
    "Phone",
    "Campaign ID",
    "Created At",
    "Updated At",
    "Company",
    "Location",
  ]) {
    await expect(table.getByRole("columnheader", { name: hiddenColumn }))
      .toHaveCount(0);
  }
  await expect(table).not.toContainText("Hidden table message");
  await expect(table).not.toContainText("CAMPAIGN-501");
  const firstMessageLink = page.getByRole("button", {
    name: "View message for Jamie Smith",
  });
  await firstMessageLink.click();
  const messageDialog = page.getByRole("dialog", { name: "Lead message" });
  await expect(messageDialog.getByRole("heading")).toHaveCount(0);
  await expect(messageDialog.locator(".read-only-id")).toHaveText("ID 501");
  await expect(messageDialog).toContainText("Hidden table message");
  await messageDialog.getByRole("button", { name: "Close message" }).click();
  await expect(messageDialog).toHaveCount(0);
  const emptyMessageLink = page.getByRole("button", {
    name: "View message for Taylor Lee",
  });
  await emptyMessageLink.click();
  await expect(messageDialog).toContainText("No message available.");
  await messageDialog.getByRole("button", { name: "Close message" }).click();
  await expect(messageDialog).toHaveCount(0);
  const nameCells = table.locator(".lead-name-cell");
  const firstRow = table.locator("tbody tr").first();
  await expect(nameCells.nth(0).locator(".lead-name")).toHaveText("Jamie Smith");
  const companyCell = nameCells.nth(0).locator(".lead-name-detail").first();
  const contactsCell = firstRow.locator(".lead-contacts");
  const phoneCell = contactsCell.locator(".lead-contact-phone");
  const emailCell = contactsCell.locator(".lead-contact-email");
  await expect(companyCell).toHaveText(longCompany);
  await expect(phoneCell).toHaveText("+15550000001");
  await expect(emailCell).toHaveText(longEmail);
  for (const cell of [companyCell, phoneCell, emailCell]) {
    await expect(cell).toHaveCSS("white-space", "normal");
    await expect(cell).toHaveCSS("overflow-wrap", "anywhere");
    await expect.poll(() => cell.evaluate(
      (element) => element.scrollWidth <= element.clientWidth,
    )).toBe(true);
  }
  await expect(companyCell).toHaveCSS("display", "block");
  const companyBox = await companyCell.boundingBox();
  if (!companyBox) throw new Error("Expected the long company name to be visible.");
  expect(companyBox.height).toBeGreaterThan(20);
  await expect(nameCells.nth(0).locator(".lead-name-detail").nth(1))
    .toHaveText("Bengaluru");
  await expect(firstRow.locator(".lead-source")).toContainText("WhatsApp");
  await expect(firstRow.locator(".lead-source time"))
    .toHaveText("15 Sep 2026, 5:30 PM");
  await expect(table.getByRole("columnheader", {
    name: "Assigned To",
    exact: true,
  })).toHaveCount(1);
  await expect(firstRow.locator(".lead-assigned-to"))
    .toHaveText("Jamie Smith");
  await expect(table.locator("tbody tr").nth(1).locator(".lead-assigned-to"))
    .toHaveText("Unassigned");
  const inactiveAssignee = table.locator("tbody tr").nth(2)
    .locator(".lead-assigned-to");
  await expect(inactiveAssignee)
    .toHaveText("InactiveSalesPersonWithALongName (Inactive)");
  await expect(inactiveAssignee).toHaveCSS("white-space", "normal");
  await expect(inactiveAssignee).toHaveCSS("overflow-wrap", "anywhere");
  await expect.poll(() => inactiveAssignee.evaluate(
    (element) => element.scrollWidth <= element.clientWidth,
  )).toBe(true);
  await expect(nameCells.nth(1)).toHaveText("Taylor Lee");
  await expect(nameCells.nth(1).locator(".lead-name-detail")).toHaveCount(0);
  await expect(table.locator("tbody tr").nth(1).locator(".lead-contacts"))
    .toHaveText("-");
  const editAction = page.getByRole("button", { name: "Edit Jamie Smith" });
  const deleteAction = page.getByRole("button", { name: "Delete Jamie Smith" });
  await expect(editAction.locator("svg")).toHaveCount(1);
  await expect(deleteAction.locator("svg")).toHaveCount(1);
  const actionCell = table.locator("tbody tr").first().locator("td").last();
  await expect(actionCell.getByRole("button", {
    name: "Request WhatsApp consent",
  })).toHaveCount(0);
  const idHeaderBox = await table.getByRole("columnheader", {
    name: "ID",
  }).boundingBox();
  const nameHeaderBox = await table.getByRole("columnheader", {
    name: "Name",
  }).boundingBox();
  if (!idHeaderBox || !nameHeaderBox) {
    throw new Error("Expected ID and Name headers to be visible.");
  }
  expect(idHeaderBox.width).toBeLessThan(nameHeaderBox.width);
  const headers = table.locator("thead th");
  const firstRowCells = table.locator("tbody tr").first().locator("td");
  for (let index = 0; index < 8; index += 1) {
    const headerBox = await headers.nth(index).boundingBox();
    const cellBox = await firstRowCells.nth(index).boundingBox();
    if (!headerBox || !cellBox) {
      throw new Error(`Expected column ${index + 1} to be visible.`);
    }
    expect(Math.abs(headerBox.x - cellBox.x)).toBeLessThanOrEqual(1);
    expect(Math.abs(headerBox.width - cellBox.width)).toBeLessThanOrEqual(1);
  }
  const horizontalPadding = await table.locator(
    "thead th, tbody tr:first-child td",
  ).evaluateAll((cells) => cells.map((cell) => {
    const style = window.getComputedStyle(cell);
    return `${style.paddingLeft}:${style.paddingRight}`;
  }));
  expect(new Set(horizontalPadding).size).toBe(1);
  expect(Number.parseFloat(horizontalPadding[0])).toBeGreaterThanOrEqual(12);
  const priorityBadgeBox = await firstRowCells.nth(5)
    .locator(".priority").boundingBox();
  const editActionBox = await editAction.boundingBox();
  if (!priorityBadgeBox || !editActionBox) {
    throw new Error("Expected Priority and Actions content to be visible.");
  }
  expect(editActionBox.x - (priorityBadgeBox.x + priorityBadgeBox.width))
    .toBeGreaterThanOrEqual(20);
  if (viewport && viewport.width >= 1200) {
    const tableWidth = await page.locator(".leads-table-wrap").evaluate((element) => ({
      clientWidth: element.clientWidth,
      scrollWidth: element.scrollWidth,
    }));
    expect(tableWidth.scrollWidth).toBeLessThanOrEqual(tableWidth.clientWidth + 2);
  }
  await editAction.click();
  await expect(page).toHaveURL(/\/admin\/leads\/501\?tab=settings$/);
  await expect(page.getByLabel("Campaign ID")).toHaveValue("CAMPAIGN-501");
  await expect(page.getByLabel("Reassign Salesperson")).toHaveValue("22");
  await page.goBack();
  await expect(table.getByRole("row").filter({ hasText: "Jamie Smith" }))
    .toBeVisible();
  page.once("dialog", (dialog) => {
    void dialog.dismiss();
  });
  await deleteAction.click();
  await expect(table.getByRole("row").filter({ hasText: "Jamie Smith" }))
    .toBeVisible();
  if (viewport && viewport.width > 720) {
    await expectAdminWideFilterLayout(page);
    if (viewport.width > 900) {
      await page.setViewportSize({ width: 768, height: viewport.height });
      await expectAdminWideFilterLayout(page);
      await page.setViewportSize(viewport);
    }
  } else {
    const searchBox = await filterControlBox(searchInput);
    const sourceBox = await filterControlBox(page.getByLabel("Lead source"));
    const assignmentBox = await filterControlBox(page.getByLabel("Assignment"));
    const clearBox = await filterControlBox(
      page.getByRole("button", { name: "Clear filters" }),
    );
    expect(searchBox.width).toBeGreaterThan(sourceBox.width);
    expect(assignmentBox.y).toBeCloseTo(clearBox.y, 0);
  }
  await searchInput.fill("Jamie Smith");
  await page.getByLabel("Lead source").selectOption("5");
  await page.getByLabel("Priority").selectOption("2");
  await page.getByLabel("From date").fill("2026-09-01");
  await page.getByLabel("To date").fill("2026-09-30");
  await page.getByLabel("Assignment").selectOption("salesperson:22");

  await expect.poll(() => leadQueries.some((query) => queryMatches(query, "1", "22")))
    .toBe(true);
  await expect(page.getByText("7 matching leads")).toBeVisible();
  await page.getByRole("button", { name: "Next" }).click();
  await expect.poll(() => leadQueries.some((query) => queryMatches(query, "2", "22")))
    .toBe(true);

  await page.getByRole("button", { name: "Clear filters" }).click();
  await expect.poll(() => leadQueries.some((query) => (
    query.page === "1"
    && query.page_size === "50"
    && !query.search
    && !query.market_source_id
    && !query.priority_id
    && !query.from_date
    && !query.to_date
    && !query.assignment_status
    && !query.salesperson_id
  ))).toBe(true);
  await expect(page.getByText("51 matching leads")).toBeVisible();
});

test("Salesperson lead filters combine, paginate, and clear", async ({ page }) => {
  const leadQueries: Record<string, string>[] = [];
  const longCompany = "CompanyNameWithoutSpaces".repeat(4);
  const longEmail = `${"longemailaddresswithoutspaces".repeat(3)}@example.test`;
  const longPhone = "+15550000001".repeat(4);
  const longLocation = "LocationWithoutSpaces".repeat(3);
  const longMessage = "AssignedLeadMessageWithoutSpaces".repeat(60);

  await page.addInitScript(() => {
    window.sessionStorage.setItem("access_token", "synthetic-salesperson-session");
  });
  await page.route(`${apiOrigin}/**`, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (request.method() === "OPTIONS") {
      return route.fulfill({ status: 204, headers: corsHeaders });
    }
    if (url.pathname === "/staff/sales-person/me") {
      return route.fulfill({
        headers: corsHeaders,
        json: {
          user: {
            user_id: 22,
            first_name: "Jamie",
            last_name: "Smith",
            email: "jamie@example.test",
            user_type_id: 3,
          },
        },
      });
    }
    if (url.pathname === "/sales-person/notifications") {
      return route.fulfill({
        headers: corsHeaders,
        json: { notifications: [], unread_count: 0 },
      });
    }
    if (url.pathname === "/staff/sales-person/lead-options") {
      return route.fulfill({
        headers: corsHeaders,
        json: {
          market_sources: [{ market_source_id: 5, name: "WhatsApp" }],
          priorities: [{ priority_id: 2, name: "HOT" }],
        },
      });
    }
    if (url.pathname === "/staff/sales-person/leads/501/details" && request.method() === "GET") {
      return route.fulfill({
        headers: corsHeaders,
        json: {
          lead: {
            lead_id: 501,
            name: "Jamie Smith",
            company: longCompany,
            email: longEmail,
            phone: longPhone,
            source: "WhatsApp",
            campaign_id: "CAMPAIGN-501",
            location: longLocation,
            priority: "HOT",
            created_at: "2026-09-15T12:00:00",
            updated_at: "2026-09-15T12:00:00",
          },
          followups: [],
        },
      });
    }
    if (url.pathname === "/staff/sales-person/leads") {
      const query = Object.fromEntries(url.searchParams.entries());
      leadQueries.push(query);
      return route.fulfill({
        headers: corsHeaders,
        json: leadsPayload(Number(query.page), [
          {
            lead_id: 501,
            name: "Jamie Smith",
            company: longCompany,
            email: longEmail,
            phone: longPhone,
            assigned_to_name: "Jamie Smith",
            source: "WhatsApp",
            message: longMessage,
            campaign_id: "CAMPAIGN-501",
            location: longLocation,
            priority: "HOT",
            created_at: "2026-09-15T12:00:00",
            updated_at: "2026-09-15T12:00:00",
          },
          {
            lead_id: 502,
            name: "Taylor Lee",
            company: null,
            email: null,
            phone: null,
            assigned_to_name: "Jamie Smith",
            source: null,
            message: null,
            campaign_id: null,
            location: null,
            priority: null,
            created_at: "2026-09-14T12:00:00",
            updated_at: "2026-09-14T12:00:00",
          },
        ], queryMatches(query, query.page) ? 7 : 51),
      });
    }
    return route.fulfill({ headers: corsHeaders, json: {} });
  });

  await page.goto("/sales-person/leads", { waitUntil: "domcontentloaded" });
  const searchInput = page.getByLabel("Search leads");
  await expect(searchInput).toBeVisible();
  await expect(page.getByText("51 matching leads")).toBeVisible();
  await expect(
    page.getByLabel("Lead source").locator('option[value="5"]'),
  ).toHaveCount(1);
  await searchInput.focus();
  await searchInput.pressSequentially("J");
  await expect.poll(() => leadQueries.some((query) => query.search === "J"))
    .toBe(true);
  await expect(searchInput).toBeFocused();
  await searchInput.pressSequentially("amie Smith");
  await expect.poll(() => leadQueries.some(
    (query) => query.search === "Jamie Smith",
  )).toBe(true);
  await page.getByLabel("Lead source").selectOption("5");
  await page.getByLabel("Priority").selectOption("2");
  await page.getByLabel("From date").fill("2026-09-01");
  await page.getByLabel("To date").fill("2026-09-30");

  await expect.poll(() => leadQueries.some((query) => queryMatches(query, "1")))
    .toBe(true);
  await expect(page.getByText("7 matching leads")).toBeVisible();
  await page.getByRole("button", { name: "Next" }).click();
  await expect.poll(() => leadQueries.some((query) => queryMatches(query, "2")))
    .toBe(true);

  await page.getByRole("button", { name: "Clear filters" }).click();
  await expect.poll(() => leadQueries.some((query) => (
    query.page === "1"
    && query.page_size === "50"
    && !query.search
    && !query.market_source_id
    && !query.priority_id
    && !query.from_date
    && !query.to_date
  ))).toBe(true);
  await expect(page.getByText("51 matching leads")).toBeVisible();

  const table = page.locator(".staff-leads-table");
  await expect(table.getByRole("columnheader")).toHaveCount(7);
  for (const column of [
    "ID",
    "Name",
    "Contacts",
    "Source",
    "Priority",
    "Messages",
    "Actions",
  ]) {
    await expect(table.getByRole("columnheader", { name: column, exact: true }))
      .toHaveCount(1);
  }
  for (const hiddenColumn of [
    "Lead ID",
    "Company",
    "Email",
    "Phone",
    "Campaign ID",
    "Location",
    "Created At",
    "Updated At",
    "Assigned To",
  ]) {
    await expect(table.getByRole("columnheader", { name: hiddenColumn }))
      .toHaveCount(0);
  }

  const rows = table.locator("tbody tr");
  await expect(rows).toHaveCount(2);
  const firstRow = rows.nth(0);
  await expect(firstRow.locator(".staff-leads-id")).toHaveText("501");
  await expect(firstRow.locator(".staff-leads-name")).toHaveText("Jamie Smith");
  const companyCell = firstRow.locator(".staff-leads-name-detail").first();
  await expect(companyCell).toHaveText(longCompany);
  await expect(firstRow.locator(".staff-leads-name-detail").nth(1))
    .toHaveText(longLocation);
  const contactsCell = firstRow.locator(".staff-leads-contacts");
  const phoneCell = contactsCell.locator(".staff-leads-contact-phone");
  const emailCell = contactsCell.locator(".staff-leads-contact-email");
  await expect(phoneCell).toHaveText(longPhone);
  await expect(emailCell).toHaveText(longEmail);
  for (const cell of [
    companyCell,
    phoneCell,
    emailCell,
  ]) {
    await expect(cell).toHaveCSS("white-space", "normal");
    await expect(cell).toHaveCSS("overflow-wrap", "anywhere");
    await expect.poll(() => cell.evaluate(
      (element) => element.scrollWidth <= element.clientWidth,
    )).toBe(true);
  }
  const companyBox = await companyCell.boundingBox();
  if (!companyBox) throw new Error("Expected the company name to be visible.");
  expect(companyBox.height).toBeGreaterThan(20);
  await expect(firstRow.locator(".staff-leads-source")).toContainText("WhatsApp");
  await expect(firstRow.locator(".staff-leads-source time"))
    .toHaveText("15 Sep 2026, 5:30 PM");
  await expect(table.getByRole("columnheader", {
    name: "Assigned To",
    exact: true,
  })).toHaveCount(0);
  await expect(firstRow.locator(".staff-lead-priority")).toHaveText("HOT");
  const editAction = firstRow.getByRole("button", {
    name: "Edit Jamie Smith",
  });
  await expect(editAction).toBeVisible();
  await expect(firstRow.locator(".staff-leads-actions button")).toHaveCount(1);
  await expect(table).not.toContainText(longMessage);
  await expect(table.getByRole("button", {
    name: "Request WhatsApp consent",
  })).toHaveCount(0);

  const messageLink = firstRow.getByRole("button", {
    name: "View message for Jamie Smith",
  });
  await messageLink.click();
  const messageDialog = page.getByRole("dialog", { name: "Lead message" });
  const messageContent = messageDialog.locator(".lead-message-content");
  await expect(messageDialog.locator(".read-only-id")).toHaveText("ID 501");
  await expect(messageDialog.getByRole("heading", { name: "Message" }))
    .toHaveCount(0);
  await expect(messageContent).toHaveText(longMessage);
  await expect(messageContent).toHaveCSS("overflow-wrap", "anywhere");
  await expect(messageDialog.getByRole("button", { name: "Close message" }))
    .toBeFocused();
  await messageDialog.getByRole("button", { name: "Close message" }).click();
  await expect(messageDialog).toHaveCount(0);
  await expect(messageLink).toBeFocused();

  await messageLink.click();
  await page.keyboard.press("Escape");
  await expect(messageDialog).toHaveCount(0);
  await expect(messageLink).toBeFocused();

  await messageLink.click();
  await page.locator(".modal-backdrop").click({ position: { x: 5, y: 5 } });
  await expect(messageDialog).toHaveCount(0);
  await expect(messageLink).toBeFocused();

  const noMessageCell = rows.nth(1).locator(".staff-leads-message");
  await expect(noMessageCell).toHaveText("No message available");
  await expect(noMessageCell.getByRole("button")).toHaveCount(0);

  await editAction.click();
  await expect(page).toHaveURL(/\/sales-person\/leads\/501\?tab=settings$/);
  await expect(page.getByLabel("Company")).toHaveValue(longCompany);
  await expect(page.getByLabel("Reassign Salesperson")).toHaveCount(0);
  await page.goBack();
  await expect(table).toBeVisible();

  const viewport = page.viewportSize();
  if (viewport && viewport.width > 760) {
    const tableWrap = page.locator(".staff-leads-table-wrap");
    const dimensions = await tableWrap.evaluate((element) => ({
      clientWidth: element.clientWidth,
      scrollWidth: element.scrollWidth,
    }));
    expect(dimensions.scrollWidth).toBeLessThanOrEqual(dimensions.clientWidth);
  }
});
