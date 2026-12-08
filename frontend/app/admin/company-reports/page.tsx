"use client";

import { FormEvent, useEffect, useState } from "react";
import {
  formatISTDateTime,
  getCurrentISTMonthYear,
  TimestampMetadata,
} from "../../../lib/dateTime";
import styles from "./page.module.css";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";
const monthNames = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

type ReportSale = {
  sale_id: number;
  product_name: string | null;
  sale_source: string | null;
  sale_price: string;
  sale_discount: string;
  sale_paid: string;
  created_at: string;
  sale_status: string | null;
  payment_status: string | null;
  timestamp_metadata?: TimestampMetadata;
};

type YearlyReport = {
  year: number;
  summary: {
    sales_count: number;
    draft_sales: number;
    confirmed_sales: number;
    completed_sales: number;
    cancelled_sales: number;
    paid_sales: number;
    total_revenue: string;
    paid_amount: string;
    outstanding_amount: string;
  };
  monthly_breakdown: Array<{
    month: number;
    sales_count: number;
    draft_sales: number;
    confirmed_sales: number;
    completed_sales: number;
    cancelled_sales: number;
    paid_sales: number;
    total_revenue: string;
    paid_amount: string;
    outstanding_amount: string;
  }>;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function hasReportMetrics(value: unknown): value is YearlyReport["summary"] {
  if (!isRecord(value)) return false;
  const countFields = [
    "sales_count",
    "draft_sales",
    "confirmed_sales",
    "completed_sales",
    "cancelled_sales",
    "paid_sales",
  ];
  const amountFields = ["total_revenue", "paid_amount", "outstanding_amount"];
  return countFields.every((field) => (
    typeof value[field] === "number" && Number.isFinite(value[field])
  )) && amountFields.every((field) => (
    (typeof value[field] === "string" || typeof value[field] === "number")
    && Number.isFinite(Number(value[field]))
  ));
}

function isYearlyReport(value: unknown): value is YearlyReport {
  if (
    !isRecord(value)
    || !Number.isInteger(value.year)
    || !hasReportMetrics(value.summary)
    || !Array.isArray(value.monthly_breakdown)
    || value.monthly_breakdown.length !== 12
  ) {
    return false;
  }
  return value.monthly_breakdown.every((month) => (
    isRecord(month)
    && Number.isInteger(month.month)
    && Number(month.month) >= 1
    && Number(month.month) <= 12
    && hasReportMetrics(month)
  ));
}

function authHeaders() {
  return { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` };
}

function formatMoney(value: string) {
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 2,
  }).format(Number(value || 0));
}

function formatDate(value: string, standardized = false) {
  if (standardized) return formatISTDateTime(value);
  const date = value.split("T")[0];
  const [year, month, day] = date.split("-");
  return year && month && day ? `${day}/${month}/${year}` : "-";
}

export default function CompanyReportsPage() {
  const { month: currentMonth, year: currentYear } = getCurrentISTMonthYear();
  const [month, setMonth] = useState(currentMonth);
  const [year, setYear] = useState(currentYear);
  const [period, setPeriod] = useState<"monthly" | "yearly">("monthly");
  const [sales, setSales] = useState<ReportSale[]>([]);
  const [yearlyReport, setYearlyReport] = useState<YearlyReport | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");

  async function searchReport(
    selectedPeriod: "monthly" | "yearly",
    selectedMonth: number,
    selectedYear: number,
  ) {
    setIsLoading(true);
    setError("");
    try {
      const params = new URLSearchParams({ year: String(selectedYear) });
      const path = selectedPeriod === "monthly"
        ? (() => {
          params.set("month", String(selectedMonth));
          return "monthly-sales";
        })()
        : "yearly-sales";
      const response = await fetch(
        `${apiUrl}/admin/company-reports/${path}?${params}`,
        { headers: authHeaders() },
      );
      const data: unknown = await response.json().catch(() => null);
      if (!response.ok) {
        const detail = isRecord(data) && typeof data.detail === "string"
          ? data.detail
          : "Report could not be loaded.";
        throw new Error(detail);
      }
      if (selectedPeriod === "monthly") {
        if (!isRecord(data) || !Array.isArray(data.sales)) {
          throw new Error("The server returned an invalid monthly report.");
        }
        setSales(data.sales as ReportSale[]);
        setYearlyReport(null);
      } else {
        if (!isYearlyReport(data)) {
          throw new Error("The server returned an invalid yearly report.");
        }
        setYearlyReport(data);
      }
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : "Report could not be loaded.");
      setSales([]);
      setYearlyReport(null);
    } finally {
      setIsLoading(false);
    }
  }

  useEffect(() => {
    void searchReport("monthly", currentMonth, currentYear);
  }, [currentMonth, currentYear]);

  function handleSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void searchReport(period, month, year);
  }

  const paidTotal = sales.reduce(
    (total, sale) => total + Number(sale.sale_paid || 0),
    0,
  );
  const years = Array.from({ length: 11 }, (_, index) => currentYear - index);
  const maxMonthlyRevenue = Math.max(
    1,
    ...(yearlyReport?.monthly_breakdown.map((item) => Number(item.total_revenue)) ?? []),
  );

  return (
    <section className="leads-content company-reports-content">
      <header className="leads-header company-reports-header">
        <div>
          <p className="eyebrow">Admin workspace / Reports</p>
          <h1>Company Reports</h1>
        </div>
      </header>

      <section className="company-report-section" aria-labelledby="sales-report-title">
        <h2 id="sales-report-title">
          {period === "monthly" ? "Monthly Sales Report" : "Yearly Sales Report"}
        </h2>
        <form className="company-report-filters" onSubmit={handleSearch}>
          <fieldset className={styles.periodSelector} aria-label="Report period">
            <label>
              <input
                type="radio"
                name="report-period"
                value="monthly"
                checked={period === "monthly"}
                onChange={() => setPeriod("monthly")}
              />
              Monthly
            </label>
            <label>
              <input
                type="radio"
                name="report-period"
                value="yearly"
                checked={period === "yearly"}
                onChange={() => setPeriod("yearly")}
              />
              Yearly
            </label>
          </fieldset>
          {period === "monthly" && (
            <label>
              Month
              <select value={month} onChange={(event) => setMonth(Number(event.target.value))}>
                {monthNames.map((name, index) => (
                  <option key={name} value={index + 1}>{name}</option>
                ))}
              </select>
            </label>
          )}
          <label>
            Year
            <select value={year} onChange={(event) => setYear(Number(event.target.value))}>
              {years.map((option) => <option key={option} value={option}>{option}</option>)}
            </select>
          </label>
          <button className="submit-button" type="submit" disabled={isLoading}>
            Search
          </button>
        </form>

        {error && <p className="form-error" role="alert">{error}</p>}
        {period === "monthly" ? (
          <>
            <div className={`leads-table-wrap company-report-table-wrap ${styles.tableWrap}`} role="region" aria-label="Monthly Sales Report table">
              <table className={`leads-table company-report-table ${styles.table}`}>
                <thead>
                  <tr>
                    <th>Sale ID</th>
                    <th>Product</th>
                    <th>Sale Source</th>
                    <th>Sale Price</th>
                    <th>Discount</th>
                    <th>Payment</th>
                    <th>Sale Date &amp; Time</th>
                    <th>Sale Status</th>
                    <th>Payment Status</th>
                  </tr>
                </thead>
                <tbody>
                  {isLoading ? (
                    <tr><td className="company-report-empty" colSpan={9}>Loading report...</td></tr>
                  ) : sales.length === 0 ? (
                    <tr><td className="company-report-empty" colSpan={9}>No sales for this month.</td></tr>
                  ) : sales.map((sale) => (
                    <tr key={sale.sale_id}>
                      <td>{sale.sale_id}</td>
                      <td>{sale.product_name || "-"}</td>
                      <td>{sale.sale_source || "-"}</td>
                      <td>{formatMoney(sale.sale_price)}</td>
                      <td>{formatMoney(sale.sale_discount)}</td>
                      <td>{formatMoney(sale.sale_paid)}</td>
                      <td>{formatDate(
                        sale.created_at,
                        sale.timestamp_metadata?.created_at === "utc-v1",
                      )}</td>
                      <td>{sale.sale_status || "-"}</td>
                      <td>{sale.payment_status || "-"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="company-report-total">GRAND TOTAL: {formatMoney(String(paidTotal))}</p>
          </>
        ) : (
          <div aria-live="polite">
            {isLoading ? (
              <p className="company-report-empty">Loading yearly report...</p>
            ) : yearlyReport && (
              <>
                <div className={styles.summaryGrid} aria-label="Annual sales summary">
                  <article><span>Total Revenue</span><strong>{formatMoney(yearlyReport.summary.total_revenue)}</strong></article>
                  <article><span>Sales Count</span><strong>{yearlyReport.summary.sales_count}</strong></article>
                  <article><span>Completed Sales</span><strong>{yearlyReport.summary.completed_sales}</strong></article>
                  <article><span>Cancelled Sales</span><strong>{yearlyReport.summary.cancelled_sales}</strong></article>
                  <article><span>Paid Amount</span><strong>{formatMoney(yearlyReport.summary.paid_amount)}</strong></article>
                  <article><span>Outstanding Amount</span><strong>{formatMoney(yearlyReport.summary.outstanding_amount)}</strong></article>
                  <article><span>Paid Sales</span><strong>{yearlyReport.summary.paid_sales}</strong></article>
                </div>
                <p className={styles.reportNote}>
                  Total revenue follows the existing CRM dashboard definition: the sum of sale prices across all sale statuses.
                </p>
                {yearlyReport.summary.sales_count === 0 ? (
                  <p className="company-report-empty">No sales for {yearlyReport.year}.</p>
                ) : (
                  <div className={styles.monthBreakdown} role="region" aria-label="Monthly sales breakdown">
                    <h3>Monthly breakdown</h3>
                    {yearlyReport.monthly_breakdown.map((item) => (
                      <article className={styles.monthCard} key={item.month}>
                        <div className={styles.monthHeading}>
                          <strong>{monthNames[item.month - 1]}</strong>
                          <span>{formatMoney(item.total_revenue)}</span>
                        </div>
                        <div className={styles.revenueBar} aria-hidden="true">
                          <span style={{ width: `${Math.min(100, Number(item.total_revenue) / maxMonthlyRevenue * 100)}%` }} />
                        </div>
                        <p>
                          Sales: {item.sales_count} · Completed: {item.completed_sales} ·
                          {" "}Paid: {formatMoney(item.paid_amount)} ·
                          {" "}Outstanding: {formatMoney(item.outstanding_amount)}
                        </p>
                      </article>
                    ))}
                  </div>
                )}
              </>
            )}
          </div>
        )}
      </section>
    </section>
  );
}