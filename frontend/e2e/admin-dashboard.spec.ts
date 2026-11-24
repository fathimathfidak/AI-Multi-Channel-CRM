import { expect, test } from "@playwright/test";

const apiOrigin = "http://127.0.0.1:8001";
const frontendOrigin = "http://127.0.0.1:3187";

function emptyDashboardPayload(year: number, month: number) {
  const start = new Date(Date.UTC(year, month - 1, 1));
  const end = new Date(Date.UTC(year, month, 1));
  return {
    period: {
      mode: "month",
      year,
      month,
      start_date: start.toISOString(),
      end_date: end.toISOString(),
    },
    summary: {
      total_leads: 0,
      total_sales: 0,
      total_revenue: 0,
      paid_amount: 0,
      total_sales_persons: 0,
      total_business_managers: 0,
      total_products: 0,
    },
    sales_pipeline: {
      total_leads: 0,
      draft_sales: 0,
      confirmed_sales: 0,
      completed_sales: 0,
      cancelled_sales: 0,
    },
    hot_lead: { name: null, completed_sales_count: 0 },
    sales_trend: [],
    leads_by_source: [],
    lead_conversion: {
      total_leads: 0,
      assigned_leads: 0,
      converted_leads: 0,
      conversion_rate: 0,
    },
    sales_by_product: [],
    payment_status: [],
    recent_sales: [],
    recent_leads: [],
  };
}

test("Admin Dashboard month and year selectors refresh the selected period", async ({
  page,
}) => {
  const requestedPeriods: string[] = [];
  const currentYear = new Date().getFullYear();
  const historicalYear = currentYear - 1;
  const corsHeaders = {
    "access-control-allow-origin": frontendOrigin,
    "access-control-allow-methods": "GET, OPTIONS",
    "access-control-allow-headers": "Authorization, Content-Type",
  };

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

    if (url.pathname === "/admin/dashboard") {
      const month = Number(url.searchParams.get("month"));
      const year = Number(url.searchParams.get("year"));
      requestedPeriods.push(
        `${url.searchParams.get("period")}:${year}:${month}`,
      );
      const start = new Date(Date.UTC(year, month - 1, 1));
      const end = new Date(Date.UTC(year, month, 1));
      return route.fulfill({
        headers: corsHeaders,
        json: {
          period: {
            mode: "month",
            year,
            month,
            start_date: start.toISOString(),
            end_date: end.toISOString(),
          },
          summary: {
            total_leads: 0,
            total_sales: 0,
            total_revenue: 0,
            paid_amount: 0,
            total_sales_persons: 0,
            total_business_managers: 0,
            total_products: 0,
          },
          sales_pipeline: {
            total_leads: 0,
            draft_sales: 0,
            confirmed_sales: 0,
            completed_sales: 0,
            cancelled_sales: 0,
          },
          hot_lead: { name: null, completed_sales_count: 0 },
          sales_trend: [],
          leads_by_source: [],
          lead_conversion: {
            total_leads: 0,
            assigned_leads: 0,
            converted_leads: 0,
            conversion_rate: 0,
          },
          sales_by_product: [],
          payment_status: [],
          recent_sales: [],
          recent_leads: [],
        },
      });
    }

    return route.fulfill({ status: 404, headers: corsHeaders, json: {} });
  });

  await page.goto("/admin/dashboard");

  const monthSelect = page.locator('.admin-dashboard-period select[aria-label="Month"]');
  const yearSelect = page.locator('.admin-dashboard-period select[aria-label="Year"]');
  await expect(monthSelect).toHaveCount(1);
  await expect(yearSelect).toHaveCount(1);
  await expect(page.getByRole("combobox")).toHaveCount(2);
  await expect(monthSelect.locator("option")).toHaveCount(12);
  await expect(yearSelect.locator('option[value="2000"]')).toHaveCount(1);
  await expect(page.getByRole("heading", { name: "Sales & Revenue Trend" })).toBeVisible();
  await expect(monthSelect).toHaveValue(String(new Date().getMonth() + 1));
  await expect(yearSelect).toHaveValue(String(new Date().getFullYear()));
  await expect
    .poll(() =>
      requestedPeriods.includes(
        `month:${currentYear}:${new Date().getMonth() + 1}`,
      ),
    )
    .toBe(true);

  await monthSelect.selectOption("2");
  await expect.poll(() => requestedPeriods.includes(`month:${currentYear}:2`)).toBe(true);
  await yearSelect.selectOption(String(historicalYear));
  await expect
    .poll(() =>
      requestedPeriods.includes(`month:${historicalYear}:2`),
    )
    .toBe(true);

  const hasHorizontalOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth,
  );
  expect(hasHorizontalOverflow).toBe(false);
});

test("Admin Dashboard handles missing, null, empty, and valid hot leads", async ({
  page,
}) => {
  const requestedPeriods = new Set<string>();
  const currentYear = new Date().getFullYear();
  const currentMonth = new Date().getMonth() + 1;
  const scenarioMonths = Array.from(
    { length: 4 },
    (_, index) => ((currentMonth - 1 + index) % 12) + 1,
  );
  const corsHeaders = {
    "access-control-allow-origin": frontendOrigin,
    "access-control-allow-methods": "GET, OPTIONS",
    "access-control-allow-headers": "Authorization, Content-Type",
  };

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

    if (url.pathname === "/admin/dashboard") {
      const month = Number(url.searchParams.get("month"));
      const year = Number(url.searchParams.get("year"));
      requestedPeriods.add(`${year}:${month}`);

      const payload: Record<string, unknown> = emptyDashboardPayload(year, month);
      const scenarioIndex = scenarioMonths.indexOf(month);
      if (scenarioIndex === 0) {
        delete payload.hot_lead;
      } else if (scenarioIndex === 1) {
        payload.hot_lead = null;
      } else if (scenarioIndex === 2) {
        payload.hot_lead = { name: "  ", completed_sales_count: 5 };
      } else {
        payload.hot_lead = {
          name: "Synthetic Lead",
          completed_sales_count: 3,
        };
      }

      return route.fulfill({
        headers: corsHeaders,
        json: payload,
      });
    }

    return route.fulfill({ status: 404, headers: corsHeaders, json: {} });
  });

  await page.goto("/admin/dashboard");

  const monthSelect = page.locator(
    '.admin-dashboard-period select[aria-label="Month"]',
  );
  const hotLeadCard = page.locator(".admin-dashboard-hot-lead-card");

  for (const [index, month] of scenarioMonths.entries()) {
    if (index > 0) {
      await monthSelect.selectOption(String(month));
    }

    await expect.poll(() => requestedPeriods.has(`${currentYear}:${month}`))
      .toBe(true);

    const hotLeadValue = hotLeadCard.locator(".admin-dashboard-hot-lead-value");
    const hotLeadDetail = hotLeadCard.locator(".admin-dashboard-hot-lead-detail");
    if (index < 3) {
      await expect(hotLeadValue).toHaveText("No Hot Lead Yet");
      await expect(hotLeadDetail).toHaveCount(0);
    } else {
      await expect(hotLeadValue).toHaveText("Synthetic Lead");
      await expect(hotLeadDetail).toHaveText("3 completed sales");
    }
  }
});
