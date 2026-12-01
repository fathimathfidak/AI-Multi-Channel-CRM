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
  const [sales, setSales] = useState<ReportSale[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");

  async function searchReport(selectedMonth: number, selectedYear: number) {
    setIsLoading(true);
    setError("");
    try {
      const params = new URLSearchParams({
        month: String(selectedMonth),
        year: String(selectedYear),
      });
      const response = await fetch(
        `${apiUrl}/admin/company-reports/monthly-sales?${params}`,
        { headers: authHeaders() },
      );
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || "Report could not be loaded.");
      setSales(data.sales as ReportSale[]);
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : "Report could not be loaded.");
      setSales([]);
    } finally {
      setIsLoading(false);
    }
  }

  useEffect(() => {
    void searchReport(currentMonth, currentYear);
  }, [currentMonth, currentYear]);

  function handleSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void searchReport(month, year);
  }

  const grandTotal = sales.reduce(
    (total, sale) => total + Number(sale.sale_paid || 0),
    0,
  );
  const years = Array.from({ length: 11 }, (_, index) => currentYear - index);

  return (
    <section className="leads-content company-reports-content">
      <header className="leads-header company-reports-header">
        <div>
          <p className="eyebrow">Admin workspace / Reports</p>
          <h1>Company Reports</h1>
        </div>
      </header>

      <section className="company-report-section" aria-labelledby="monthly-sales-title">
        <h2 id="monthly-sales-title">Monthly Sales Report</h2>
        <form className="company-report-filters" onSubmit={handleSearch}>
          <label>
            Month
            <select value={month} onChange={(event) => setMonth(Number(event.target.value))}>
              {monthNames.map((name, index) => (
                <option key={name} value={index + 1}>{name}</option>
              ))}
            </select>
          </label>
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
        <p className="company-report-total">GRAND TOTAL: {formatMoney(String(grandTotal))}</p>
      </section>
    </section>
  );
}