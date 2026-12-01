"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import {
  getCurrentISTMonthYear,
  getISTCalendarDate,
  TimestampMetadata,
} from "../../../lib/dateTime";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";
const monthNames = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];
const chartColors = [
  "#2c7a5b", "#7abf9a", "#d7a65a", "#8ab4d8", "#7f8cc2",
  "#ab7d65", "#4da39b", "#e9b55a", "#4f8ba8", "#6aa465",
];

type DashboardSummary = {
  total_leads: number;
  total_sales: number;
  total_revenue: number;
  paid_amount: number;
  total_sales_persons: number;
  total_business_managers: number;
  total_products: number;
};

type HotLeadData = {
  name: string | null;
  completed_sales_count: number;
};

type DashboardData = {
  period: {
    mode: "month" | "year";
    year: number;
    month?: number | null;
    start_date: string;
    end_date: string;
  };
  summary: DashboardSummary;
  sales_pipeline: {
    total_leads: number;
    draft_sales: number;
    confirmed_sales: number;
    completed_sales: number;
    cancelled_sales: number;
  };
  hot_lead: HotLeadData;
  sales_trend: Array<{ month_label: string; sales_count: number; revenue: number }>;
  leads_by_source: Array<{ source_name: string; lead_count: number }>;
  lead_conversion: {
    total_leads: number;
    assigned_leads: number;
    converted_leads: number;
    conversion_rate: number;
  };
  sales_by_product: Array<{ product_name: string; sales_count: number; revenue: number }>;
  payment_status: Array<{ payment_label: string; payment_count: number }>;
  recent_sales: Array<{
    sale_id: number;
    product_name: string;
    sales_person: string;
    sale_amount: number;
    payment_status: string;
    sale_status: string;
    created_at: string | null;
    timestamp_metadata?: TimestampMetadata;
  }>;
  recent_leads: Array<{
    lead_id: number;
    name: string;
    phone: string;
    source_name: string;
    sales_person: string;
    lead_status: string;
    created_at: string | null;
    timestamp_metadata?: TimestampMetadata;
  }>;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function normalizeHotLead(value: unknown): HotLeadData {
  if (!isRecord(value)) {
    return { name: null, completed_sales_count: 0 };
  }

  const name = typeof value.name === "string" ? value.name.trim() : "";
  if (!name) {
    return { name: null, completed_sales_count: 0 };
  }

  return {
    name,
    completed_sales_count:
      typeof value.completed_sales_count === "number"
      && Number.isInteger(value.completed_sales_count)
      && value.completed_sales_count >= 0
        ? value.completed_sales_count
        : 0,
  };
}

function normalizeDashboardData(value: unknown): DashboardData {
  if (!isRecord(value)) {
    throw new Error("Dashboard response was invalid");
  }

  return {
    ...value,
    hot_lead: normalizeHotLead(value.hot_lead),
  } as DashboardData;
}

function authHeaders() {
  return { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` };
}

function formatCurrency(value: number | string | null | undefined) {
  const numericValue = Number(value || 0);
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0,
  }).format(numericValue);
}

function formatNumber(value: number | string | null | undefined) {
  return new Intl.NumberFormat("en-IN").format(Number(value || 0));
}

function formatPercent(value: number | string | null | undefined) {
  return `${Number(value || 0).toFixed(1)}%`;
}

function formatDate(
  value: string | null | undefined,
  metadata?: TimestampMetadata,
) {
  if (!value) return "-";
  const date = metadata?.created_at === "utc-v1"
    ? getISTCalendarDate(value)
    : value.split("T")[0];
  if (!date) return "-";
  const [year, month, day] = date.split("-");
  if (!year || !month || !day) return "-";
  return `${day}/${month}/${year}`;
}

function toDonutStyle(entries: Array<{ label: string; value: number; color: string }>) {
  const total = entries.reduce((sum, entry) => sum + entry.value, 0) || 1;
  let offset = 0;
  const segments = entries.map((entry) => {
    const start = offset;
    offset += (entry.value / total) * 100;
    return `${entry.color} ${start}% ${offset}%`;
  });
  return `conic-gradient(${segments.join(", ")})`;
}

function getLocalGreeting() {
  const hour = Number(new Intl.DateTimeFormat("en-US", {
    hour: "2-digit",
    hourCycle: "h23",
    timeZone: "Asia/Kolkata",
  }).format(new Date()));
  if (hour >= 5 && hour < 12) return "Good Morning";
  if (hour >= 12 && hour < 17) return "Good Afternoon";
  if (hour >= 17 && hour < 21) return "Good Evening";
  return "Good Night";
}

export default function AdminDashboardPage() {
  const router = useRouter();
  const [dashboard, setDashboard] = useState<DashboardData | null>(null);
  const [greeting, setGreeting] = useState("Good Morning");
  const [selectedMonth, setSelectedMonth] = useState(
    () => getCurrentISTMonthYear().month,
  );
  const [selectedYear, setSelectedYear] = useState(
    () => getCurrentISTMonthYear().year,
  );
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");

  const years = useMemo(
    () => {
      const currentYear = getCurrentISTMonthYear().year;
      return Array.from({ length: currentYear - 1999 }, (_, index) => currentYear - index);
    },
    [],
  );

  useEffect(() => {
    const updateGreeting = () => setGreeting(getLocalGreeting());
    const updateGreetingWhenVisible = () => {
      if (document.visibilityState === "visible") updateGreeting();
    };

    updateGreeting();
    const intervalId = window.setInterval(updateGreeting, 60_000);
    document.addEventListener("visibilitychange", updateGreetingWhenVisible);

    return () => {
      window.clearInterval(intervalId);
      document.removeEventListener("visibilitychange", updateGreetingWhenVisible);
    };
  }, []);

  useEffect(() => {
    if (typeof window !== "undefined") {
      const searchParams = new URLSearchParams(window.location.search);
      const userIdParam = searchParams.get("user_id");
      const authParam = searchParams.get("auth");
      const tokenParam = searchParams.get("access_token");

      if (tokenParam) {
        sessionStorage.setItem("access_token", tokenParam);
      }
      if (userIdParam) {
        sessionStorage.setItem("google_business_user_id", userIdParam);
        localStorage.setItem("google_business_user_id", userIdParam);
      }
      if (userIdParam || authParam || tokenParam) {
        window.history.replaceState({}, document.title, window.location.pathname);
      }
    }

    const token = sessionStorage.getItem("access_token");
    if (!token) {
      router.replace("/");
      return;
    }

    const controller = new AbortController();
    let requestInFlight = false;
    let hasLoadedDashboard = false;

    async function loadDashboard() {
      if (requestInFlight || document.visibilityState !== "visible") return;
      requestInFlight = true;
      if (!hasLoadedDashboard) setIsLoading(true);
      setError("");
      try {
        const params = new URLSearchParams({
          period: "month",
          year: String(selectedYear),
          month: String(selectedMonth),
        });
        const response = await fetch(`${apiUrl}/admin/dashboard?${params}`, {
          headers: authHeaders(),
          signal: controller.signal,
        });
        const payload: unknown = await response.json().catch(() => ({}));
        if (!response.ok) {
          const detail = isRecord(payload) && typeof payload.detail === "string"
            ? payload.detail
            : "Dashboard data could not be loaded";
          throw new Error(detail);
        }
        setDashboard(normalizeDashboardData(payload));
        hasLoadedDashboard = true;
      } catch (loadError) {
        if (controller.signal.aborted) return;
        setError(loadError instanceof Error ? loadError.message : "Dashboard data could not be loaded");
        if (!hasLoadedDashboard) setDashboard(null);
      } finally {
        requestInFlight = false;
        if (!controller.signal.aborted) setIsLoading(false);
      }
    }

    void loadDashboard();
    const refreshInterval = window.setInterval(() => {
      void loadDashboard();
    }, 5000);
    const refreshOnFocus = () => void loadDashboard();
    const refreshWhenVisible = () => {
      if (document.visibilityState === "visible") void loadDashboard();
    };
    window.addEventListener("focus", refreshOnFocus);
    document.addEventListener("visibilitychange", refreshWhenVisible);

    return () => {
      controller.abort();
      window.clearInterval(refreshInterval);
      window.removeEventListener("focus", refreshOnFocus);
      document.removeEventListener("visibilitychange", refreshWhenVisible);
    };
  }, [router, selectedMonth, selectedYear]);

  if (!dashboard && !isLoading) {
    return (
      <section className="admin-dashboard-page">
        <div className="admin-dashboard-empty-state">
          <h1>Admin Dashboard</h1>
          <p>{error || "No CRM data is available for the selected period."}</p>
        </div>
      </section>
    );
  }

  if (!dashboard) {
    return (
      <section className="admin-dashboard-page">
        <div className="admin-dashboard-loading">Loading dashboard data...</div>
      </section>
    );
  }

  const hotLeadName = dashboard.hot_lead.name;
  const summaryCards = [
    { label: "Total Leads", value: formatNumber(dashboard.summary.total_leads), tone: "green", icon: "users" },
    { label: "Total Sales", value: formatNumber(dashboard.summary.total_sales), tone: "blue", icon: "sales" },
    { label: "Total Revenue", value: formatCurrency(dashboard.summary.total_revenue), tone: "purple", icon: "currency" },
    {
      label: "Hot Lead",
      value: hotLeadName ?? "No Hot Lead Yet",
      detail: hotLeadName !== null
        ? `${formatNumber(dashboard.hot_lead.completed_sales_count)} completed sales`
        : undefined,
      tone: "orange",
      icon: "alert",
    },
    { label: "Paid Amount", value: formatCurrency(dashboard.summary.paid_amount), tone: "teal", icon: "currency" },
    { label: "Sales Persons Added", value: formatNumber(dashboard.summary.total_sales_persons), tone: "lavender", icon: "users" },
    { label: "Business Managers Added", value: formatNumber(dashboard.summary.total_business_managers), tone: "purple", icon: "users" },
    { label: "Products Added", value: formatNumber(dashboard.summary.total_products), tone: "gold", icon: "products" },
  ];

  const trendValues = dashboard.sales_trend.length
    ? dashboard.sales_trend.map((entry) => entry.revenue)
    : Array.from({ length: 12 }, () => 0);
  const maxTrendValue = Math.max(...trendValues, 1);
  const trendPoints = trendValues
    .map((value, index) => {
      const x = 10 + (index / Math.max(trendValues.length - 1, 1)) * 80;
      const y = 90 - (value / maxTrendValue) * 60;
      return `${x},${y}`;
    })
    .join(" ");
  const trendLabels = dashboard.period.mode === "month"
    ? dashboard.sales_trend.filter((_, index, entries) => (
    index === 0 || (index + 1) % 7 === 0 || index === entries.length - 1
    ))
    : dashboard.sales_trend;

  const sourceEntries = dashboard.leads_by_source.map((entry, index) => ({
    label: entry.source_name,
    value: entry.lead_count,
    color: chartColors[index % chartColors.length],
  }));
  const sourceStyle = toDonutStyle(sourceEntries);

  const conversionEntries = [
    { label: "Assigned", value: dashboard.lead_conversion.assigned_leads, color: "#2c7a5b" },
    { label: "Converted", value: dashboard.lead_conversion.converted_leads, color: "#d7a65a" },
    { label: "Unconverted", value: Math.max(dashboard.lead_conversion.total_leads - dashboard.lead_conversion.assigned_leads, 0), color: "#dfe5df" },
  ];
  const conversionStyle = toDonutStyle(conversionEntries);

  const paymentEntries = dashboard.payment_status.map((entry, index) => ({
    label: entry.payment_label,
    value: entry.payment_count,
    color: chartColors[index % chartColors.length],
  }));
  const paymentStyle = toDonutStyle(paymentEntries);

  const productEntries = [...dashboard.sales_by_product]
    .sort((first, second) => second.revenue - first.revenue)
    .map((entry) => ({
      label: entry.product_name,
      sales_count: entry.sales_count,
      revenue: entry.revenue,
    }));
  const productMax = Math.max(...productEntries.map((entry) => entry.revenue), 1);

  return (
    <section className="admin-dashboard-page">
      <header className="admin-dashboard-header">
        <div className="admin-dashboard-intro">
          <p className="admin-dashboard-kicker">{greeting}</p>
          <h1>{greeting}, Admin</h1>
          <p className="admin-dashboard-subtitle">Here&apos;s what&apos;s happening with your business today.</p>
        </div>
        <div className="admin-dashboard-period">
          <select value={selectedMonth} onChange={(event) => setSelectedMonth(Number(event.target.value))} aria-label="Month">
            {monthNames.map((month, index) => (
              <option key={month} value={index + 1}>{month}</option>
            ))}
          </select>
          <select value={selectedYear} onChange={(event) => setSelectedYear(Number(event.target.value))} aria-label="Year">
            {years.map((year) => (
              <option key={year} value={year}>{year}</option>
            ))}
          </select>
        </div>
      </header>

      <div className="admin-dashboard-kpi-grid">
        {summaryCards.map((card) => (
          <article
            key={card.label}
            className={`admin-dashboard-card admin-dashboard-kpi-card tone-${card.tone}${card.label === "Hot Lead" ? " admin-dashboard-hot-lead-card" : ""}`}
          >
            <div className="admin-dashboard-kpi-icon" aria-hidden="true">
              {card.icon === "users" ? <svg viewBox="0 0 24 24"><path d="M16 19v-1a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v1" /><circle cx="10" cy="7" r="3" /><path d="M18 8a3 3 0 1 1 0 6M20 19v-1a3 3 0 0 0-2-2.8" /></svg> : null}
              {card.icon === "sales" ? <svg viewBox="0 0 24 24"><path d="M4 18h16" /><path d="M7 15V9" /><path d="M12 15V5" /><path d="M17 15v-7" /></svg> : null}
              {card.icon === "currency" ? <svg viewBox="0 0 24 24"><path d="M12 3v18" /><path d="M16.5 7.5c0-1.7-1.8-3-4.5-3s-4.5 1.3-4.5 3 1.8 3 4.5 3 4.5 1.3 4.5 3-1.8 3-4.5 3-4.5-1.3-4.5-3" /></svg> : null}
              {card.icon === "alert" ? <svg viewBox="0 0 24 24"><path d="M12 9v4" /><path d="M12 17h.01" /><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0Z" /></svg> : null}
              {card.icon === "products" ? <svg viewBox="0 0 24 24"><path d="M4 7.5 12 3l8 4.5v9L12 21l-8-4.5v-9Z" /><path d="M12 12v9M4 7.5l8 4.5 8-4.5" /></svg> : null}
            </div>
            <div className="admin-dashboard-kpi-body">
              <span>{card.label}</span>
              <strong
                className={
                  card.label === "Hot Lead"
                    ? hotLeadName !== null
                      ? "admin-dashboard-hot-lead-value"
                      : "admin-dashboard-hot-lead-value admin-dashboard-hot-lead-value-empty"
                    : undefined
                }
              >
                {card.value}
              </strong>
              {"detail" in card && card.detail ? (
                <span className="admin-dashboard-hot-lead-detail">{card.detail}</span>
              ) : null}
            </div>
          </article>
        ))}
      </div>

      <article className="admin-dashboard-card admin-dashboard-pipeline-card">
        <div className="admin-dashboard-panel-header">
          <div>
            <p className="eyebrow">Sales</p>
            <h2>Sales Pipeline</h2>
          </div>
        </div>
        <div className="admin-dashboard-pipeline-scroll">
          <ol className="admin-dashboard-pipeline-stages">
            {[
              { label: "New Leads", count: dashboard.sales_pipeline.total_leads, tone: "leads" },
              { label: "Draft", count: dashboard.sales_pipeline.draft_sales, tone: "draft" },
              { label: "Confirmed", count: dashboard.sales_pipeline.confirmed_sales, tone: "confirmed" },
              { label: "Won", count: dashboard.sales_pipeline.completed_sales, tone: "won" },
              { label: "Lost", count: dashboard.sales_pipeline.cancelled_sales, tone: "lost" },
            ].map((stage) => (
              <li className={`admin-dashboard-pipeline-stage tone-${stage.tone}`} key={stage.label}>
                <span className="admin-dashboard-pipeline-circle">{formatNumber(stage.count)}</span>
                <span className="admin-dashboard-pipeline-label">{stage.label}</span>
              </li>
            ))}
          </ol>
        </div>
      </article>

      <div className="admin-dashboard-grid">
        <article className="admin-dashboard-card admin-dashboard-chart-card admin-dashboard-full-span">
          <div className="admin-dashboard-panel-header">
            <div>
              <p className="eyebrow">Performance</p>
              <h2>Sales & Revenue Trend</h2>
            </div>
            <span>{monthNames[selectedMonth - 1]} {selectedYear}</span>
          </div>
          <div className="admin-dashboard-trend-chart">
            <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-label="Daily sales revenue trend">
              <defs>
                <linearGradient id="trend-fill" x1="0" x2="0" y1="0" y2="1">
                  <stop offset="0%" stopColor="#2c7a5b" stopOpacity="0.22" />
                  <stop offset="100%" stopColor="#2c7a5b" stopOpacity="0.03" />
                </linearGradient>
              </defs>
              <path d={`M 10 90 L ${trendPoints.split(" ").join(" L ")} L 90 90 Z`} fill="url(#trend-fill)" opacity="0.9" />
              <polyline points={trendPoints} fill="none" stroke="#2c7a5b" strokeWidth="2" />
            </svg>
            <div className="admin-dashboard-trend-labels">
              {trendLabels.map((entry) => (
                <span key={entry.month_label}>{entry.month_label}</span>
              ))}
            </div>
          </div>
          <div className="admin-dashboard-trend-metrics">
            <div>
              <span>Total sales</span>
              <strong>{formatNumber(dashboard.summary.total_sales)}</strong>
            </div>
            <div>
              <span>Revenue</span>
              <strong>{formatCurrency(dashboard.summary.total_revenue)}</strong>
            </div>
          </div>
        </article>

        <article className="admin-dashboard-card admin-dashboard-chart-card">
          <div className="admin-dashboard-panel-header">
            <div>
              <p className="eyebrow">Acquisition</p>
              <h2>Leads by Source</h2>
            </div>
          </div>
          <div className="admin-dashboard-donut-wrap">
            <div className="admin-dashboard-donut-chart" style={{ background: sourceStyle }}>
              <div className="admin-dashboard-donut-center">
                <strong>{formatNumber(dashboard.leads_by_source.reduce((sum, entry) => sum + entry.lead_count, 0))}</strong>
                <span>Leads</span>
              </div>
            </div>
          </div>
          <ul className="admin-dashboard-legend">
            {sourceEntries.map((entry, index) => (
              <li key={entry.label}>
                <span className="legend-swatch" style={{ background: entry.color }} />
                <span>{entry.label}</span>
                <strong>{formatNumber(entry.value)}</strong>
              </li>
            ))}
          </ul>
        </article>

        <article className="admin-dashboard-card admin-dashboard-chart-card">
          <div className="admin-dashboard-panel-header">
            <div>
              <p className="eyebrow">Conversion</p>
              <h2>Lead Conversion</h2>
            </div>
          </div>
          <div className="admin-dashboard-donut-wrap">
            <div className="admin-dashboard-donut-chart" style={{ background: conversionStyle }}>
              <div className="admin-dashboard-donut-center">
                <strong>{formatPercent(dashboard.lead_conversion.conversion_rate)}</strong>
                <span>Rate</span>
              </div>
            </div>
          </div>
          <ul className="admin-dashboard-legend">
            <li><span className="legend-swatch" style={{ background: "#2c7a5b" }} /><span>Assigned</span><strong>{formatNumber(dashboard.lead_conversion.assigned_leads)}</strong></li>
            <li><span className="legend-swatch" style={{ background: "#d7a65a" }} /><span>Converted</span><strong>{formatNumber(dashboard.lead_conversion.converted_leads)}</strong></li>
            <li><span className="legend-swatch" style={{ background: "#dfe5df" }} /><span>Total</span><strong>{formatNumber(dashboard.lead_conversion.total_leads)}</strong></li>
          </ul>
        </article>

        <article className="admin-dashboard-card admin-dashboard-chart-card">
          <div className="admin-dashboard-panel-header">
            <div>
              <p className="eyebrow">Product mix</p>
              <h2>Sales by Product</h2>
            </div>
          </div>
          <div className="admin-dashboard-product-chart-scroll">
            {productEntries.length ? (
              <div
                className="admin-dashboard-product-chart"
                style={{
                  gridTemplateColumns: `repeat(${productEntries.length}, minmax(0, 1fr))`,
                  minWidth: `${productEntries.length * 120}px`,
                }}
                role="list"
                aria-label="Sales by product revenue chart"
              >
                {productEntries.map((entry) => {
                  const barHeight = (entry.revenue / productMax) * 100;
                  const valueOffset = (entry.revenue / productMax) * 112 + 4;
                  return (
                    <div
                      key={entry.label}
                      className="admin-dashboard-product-column"
                      title={`${entry.label}: ${formatCurrency(entry.revenue)}; ${formatNumber(entry.sales_count)} sales`}
                      role="listitem"
                    >
                      <div className="admin-dashboard-product-plot">
                        <strong
                          className="admin-dashboard-product-value"
                          style={{ bottom: `${valueOffset}px` }}
                        >
                          {formatCurrency(entry.revenue)}
                        </strong>
                        <div className="admin-dashboard-product-plot-stage">
                          <div
                            className="admin-dashboard-product-column-bar"
                            style={{ height: `${barHeight}%` }}
                          />
                        </div>
                      </div>
                      <span className="admin-dashboard-product-name">{entry.label}</span>
                      <small>{formatNumber(entry.sales_count)} sales</small>
                    </div>
                  );
                })}
              </div>
            ) : (
              <p className="admin-dashboard-product-empty">No product sales for this period.</p>
            )}
          </div>
        </article>

        <article className="admin-dashboard-card admin-dashboard-chart-card">
          <div className="admin-dashboard-panel-header">
            <div>
              <p className="eyebrow">Payments</p>
              <h2>Payment Status</h2>
            </div>
          </div>
          <div className="admin-dashboard-donut-wrap">
            <div className="admin-dashboard-donut-chart" style={{ background: paymentStyle }}>
              <div className="admin-dashboard-donut-center">
                <strong>{formatNumber(dashboard.summary.total_sales)}</strong>
                <span>Sales</span>
              </div>
            </div>
          </div>
          <ul className="admin-dashboard-legend">
            {paymentEntries.map((entry, index) => (
              <li key={entry.label}>
                <span className="legend-swatch" style={{ background: chartColors[index % chartColors.length] }} />
                <span>{entry.label}</span>
                <strong>{formatNumber(entry.value)}</strong>
              </li>
            ))}
          </ul>
        </article>

        <article className="admin-dashboard-card admin-dashboard-table-card admin-dashboard-full-span">
          <div className="admin-dashboard-panel-header">
            <div>
              <p className="eyebrow">Transactions</p>
              <h2>Recent Sales</h2>
            </div>
          </div>
          <div className="admin-dashboard-table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Sale ID</th>
                  <th>Product</th>
                  <th>Sales Person</th>
                  <th>Sale Amount</th>
                  <th>Payment</th>
                  <th>Status</th>
                  <th>Date</th>
                </tr>
              </thead>
              <tbody>
                {dashboard.recent_sales.length === 0 ? (
                  <tr><td colSpan={7} className="admin-dashboard-empty-cell">No sales available for this period.</td></tr>
                ) : dashboard.recent_sales.map((sale) => (
                  <tr key={sale.sale_id}>
                    <td>#{sale.sale_id}</td>
                    <td>{sale.product_name}</td>
                    <td>{sale.sales_person}</td>
                    <td>{formatCurrency(sale.sale_amount)}</td>
                    <td>{sale.payment_status}</td>
                    <td>{sale.sale_status}</td>
                    <td>{formatDate(sale.created_at, sale.timestamp_metadata)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </article>

        <article className="admin-dashboard-card admin-dashboard-table-card admin-dashboard-full-span">
          <div className="admin-dashboard-panel-header">
            <div>
              <p className="eyebrow">Lead flow</p>
              <h2>Recent Leads</h2>
            </div>
          </div>
          <div className="admin-dashboard-table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Lead ID</th>
                  <th>Lead Name</th>
                  <th>Phone</th>
                  <th>Market Source</th>
                  <th>Sales Person</th>
                  <th>Lead Status</th>
                  <th>Date</th>
                </tr>
              </thead>
              <tbody>
                {dashboard.recent_leads.length === 0 ? (
                  <tr><td colSpan={7} className="admin-dashboard-empty-cell">No leads available for this period.</td></tr>
                ) : dashboard.recent_leads.map((lead) => (
                  <tr key={lead.lead_id}>
                    <td>#{lead.lead_id}</td>
                    <td>{lead.name}</td>
                    <td>{lead.phone}</td>
                    <td>{lead.source_name}</td>
                    <td>{lead.sales_person}</td>
                    <td>{lead.lead_status}</td>
                    <td>{formatDate(lead.created_at, lead.timestamp_metadata)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </article>
      </div>
    </section>
  );
}