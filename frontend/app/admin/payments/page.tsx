"use client";

import { useEffect, useMemo, useState } from "react";
import {
  formatISTDateTime,
  getISTCalendarDate,
  isStandardizedTimestamp,
  TimestampMetadata,
} from "../../../lib/dateTime";
import styles from "./payments.module.css";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";

type StatusOption = { id: number; label: string };
type LeadOption = { id: number; name: string | null; company: string | null };
type Sale = {
  sale_id: number;
  lead_id: string;
  invoice_id: string;
  product_name: string | null;
  sale_price: string;
  sale_paid: string;
  sale_due: string;
  sale_status: string;
  payment_status: string;
  payment_method: string;
  description: string;
  created_at: string | null;
  timestamp_metadata?: TimestampMetadata;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function getErrorMessage(value: unknown, fallback: string) {
  return isRecord(value) && typeof value.detail === "string"
    ? value.detail
    : fallback;
}

function authHeaders() {
  return { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` };
}

function formatCurrency(value: number) {
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0,
  }).format(value);
}

function formatDate(value: string | null, standardized = false) {
  if (!value) return "-";
  if (standardized) return formatISTDateTime(value);
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "-"
    : new Intl.DateTimeFormat("en", {
        dateStyle: "medium",
        timeStyle: "short",
      }).format(date);
}

function numericValue(value: string | null | undefined) {
  const parsed = Number(value || 0);
  return Number.isFinite(parsed) ? parsed : 0;
}

function displayStatus(label: string) {
  return label.replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function displayLead(lead: LeadOption | undefined, leadId: string) {
  const labels = [lead?.name, lead?.company].filter(
    (value): value is string => Boolean(value),
  );
  return labels.length ? labels.join(" · ") : leadId ? `Lead #${leadId}` : "-";
}

function MetricIcon({ name }: { name: "records" | "paid" | "due" | "settled" }) {
  if (name === "records") {
    return <svg aria-hidden="true" viewBox="0 0 24 24"><path d="M5 5h14v14H5z" /><path d="M8 9h8M8 13h8M8 17h5" /></svg>;
  }
  if (name === "paid") {
    return <svg aria-hidden="true" viewBox="0 0 24 24"><circle cx="12" cy="12" r="8" /><path d="M15 9.5c-.6-.7-1.5-1-2.7-1-1.5 0-2.5.7-2.5 1.8 0 2.8 5.2 1.1 5.2 4 0 1.2-1.1 2-2.7 2-1.2 0-2.3-.4-3-1.2M12 6.5v11" /></svg>;
  }
  if (name === "due") {
    return <svg aria-hidden="true" viewBox="0 0 24 24"><circle cx="12" cy="12" r="8" /><path d="M12 7v5l3 2" /></svg>;
  }
  return <svg aria-hidden="true" viewBox="0 0 24 24"><path d="m5 12 4.5 4.5L19 7" /></svg>;
}

export default function AdminPaymentsPage() {
  const [sales, setSales] = useState<Sale[] | null>(null);
  const [leads, setLeads] = useState<LeadOption[]>([]);
  const [paymentStatuses, setPaymentStatuses] = useState<StatusOption[]>([]);
  const [saleStatuses, setSaleStatuses] = useState<StatusOption[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [paymentStatus, setPaymentStatus] = useState("");
  const [paymentMethod, setPaymentMethod] = useState("");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");

  useEffect(() => {
    const controller = new AbortController();

    async function loadPayments() {
      setIsLoading(true);
      setError("");
      try {
        const headers = authHeaders();
        const [salesResponse, optionsResponse] = await Promise.all([
          fetch(`${apiUrl}/admin/sales`, {
            headers,
            signal: controller.signal,
          }),
          fetch(`${apiUrl}/admin/sales/options`, {
            headers,
            signal: controller.signal,
          }),
        ]);
        const [salesPayload, optionsPayload]: unknown[] = await Promise.all([
          salesResponse.json().catch(() => ({})),
          optionsResponse.json().catch(() => ({})),
        ]);

        if (!salesResponse.ok) {
          throw new Error(getErrorMessage(salesPayload, "Payments could not be loaded."));
        }
        if (!optionsResponse.ok) {
          throw new Error(getErrorMessage(optionsPayload, "Payment filter options could not be loaded."));
        }
        if (
          !isRecord(salesPayload)
          || !Array.isArray(salesPayload.sales)
          || !isRecord(optionsPayload)
          || !Array.isArray(optionsPayload.payment_statuses)
          || !Array.isArray(optionsPayload.sale_statuses)
          || !Array.isArray(optionsPayload.leads)
        ) {
          throw new Error("Payment data response was invalid.");
        }

        setSales(salesPayload.sales as Sale[]);
        setLeads(optionsPayload.leads as LeadOption[]);
        setPaymentStatuses(optionsPayload.payment_statuses as StatusOption[]);
        setSaleStatuses(optionsPayload.sale_statuses as StatusOption[]);
      } catch (loadError) {
        if (controller.signal.aborted) return;
        setError(
          loadError instanceof Error
            ? loadError.message
            : "Payments could not be loaded.",
        );
      } finally {
        if (!controller.signal.aborted) setIsLoading(false);
      }
    }

    void loadPayments();
    return () => controller.abort();
  }, []);

  const paymentStatusLabels = useMemo(
    () => new Map(paymentStatuses.map((status) => [String(status.id), status.label])),
    [paymentStatuses],
  );
  const saleStatusLabels = useMemo(
    () => new Map(saleStatuses.map((status) => [String(status.id), status.label])),
    [saleStatuses],
  );
  const leadsById = useMemo(
    () => new Map(leads.map((lead) => [String(lead.id), lead])),
    [leads],
  );
  const paymentMethods = useMemo(
    () => Array.from(new Set((sales ?? []).map((sale) => sale.payment_method).filter(Boolean)))
      .sort((first, second) => first.localeCompare(second)),
    [sales],
  );

  const filteredSales = useMemo(() => {
    const search = query.trim().toLowerCase();
    return (sales ?? []).filter((sale) => {
      const lead = leadsById.get(sale.lead_id);
      const searchableValues = [
        sale.sale_id,
        sale.invoice_id,
        lead?.name,
        lead?.company,
      ];
      const matchesSearch = !search || searchableValues.some(
        (value) => String(value ?? "").toLowerCase().includes(search),
      );
      const createdDate = sale.created_at
        ? isStandardizedTimestamp(sale.timestamp_metadata, "created_at")
          ? getISTCalendarDate(sale.created_at)
          : sale.created_at.slice(0, 10)
        : "";
      return matchesSearch
        && (!paymentStatus || sale.payment_status === paymentStatus)
        && (!paymentMethod || sale.payment_method === paymentMethod)
        && (!fromDate || createdDate >= fromDate)
        && (!toDate || createdDate <= toDate);
    });
  }, [
    fromDate,
    leadsById,
    paymentMethod,
    paymentStatus,
    query,
    sales,
    toDate,
  ]);

  const summary = useMemo(() => ({
    salesCount: filteredSales.length,
    paidAmount: filteredSales.reduce(
      (total, sale) => total + numericValue(sale.sale_paid),
      0,
    ),
    outstandingAmount: filteredSales.reduce((total, sale) => (
      total + (
        sale.sale_due !== ""
          ? numericValue(sale.sale_due)
          : numericValue(sale.sale_price) - numericValue(sale.sale_paid)
      )
    ), 0),
    paidSales: filteredSales.filter(
      (sale) => (paymentStatusLabels.get(sale.payment_status) ?? "").toLowerCase() === "paid",
    ).length,
  }), [filteredSales, paymentStatusLabels]);
  const hasLoadedData = sales !== null && !error;

  function clearFilters() {
    setQuery("");
    setPaymentStatus("");
    setPaymentMethod("");
    setFromDate("");
    setToDate("");
  }

  return (
    <section className={`admin-dashboard-page ${styles.page}`}>
      <header className="admin-dashboard-header">
        <div className="admin-dashboard-intro">
          <p className="admin-dashboard-kicker">Admin workspace / Revenue</p>
          <h1>Payments</h1>
          <p className="admin-dashboard-subtitle">
            Read-only payment summaries from existing sales records.
          </p>
        </div>
      </header>

      <div className={`admin-dashboard-kpi-grid ${styles.summaryGrid}`}>
        {[
          { label: "Sales Records", value: summary.salesCount.toLocaleString("en-IN"), tone: "blue", icon: "records" as const },
          { label: "Paid Amount", value: formatCurrency(summary.paidAmount), tone: "teal", icon: "paid" as const },
          { label: "Outstanding Amount", value: formatCurrency(summary.outstandingAmount), tone: "gold", icon: "due" as const },
          { label: "Sales Marked Paid", value: summary.paidSales.toLocaleString("en-IN"), tone: "purple", icon: "settled" as const },
        ].map((metric) => (
          <article
            className={`admin-dashboard-card admin-dashboard-kpi-card tone-${metric.tone}`}
            key={metric.label}
          >
            <span className="admin-dashboard-kpi-icon">
              <MetricIcon name={metric.icon} />
            </span>
            <div className="admin-dashboard-kpi-body">
              <span>{metric.label}</span>
              <strong>{hasLoadedData ? metric.value : "—"}</strong>
            </div>
          </article>
        ))}
      </div>

      <article className={`admin-dashboard-card admin-dashboard-table-card admin-dashboard-full-span ${styles.tableCard}`}>
        <div className="admin-dashboard-panel-header">
          <div>
            <p className="eyebrow">Read-only ledger</p>
            <h2>Sales payment details</h2>
          </div>
          <span>
            {isLoading
              ? "Loading"
              : error
                ? "Unavailable"
                : `${filteredSales.length.toLocaleString("en-IN")} records`}
          </span>
        </div>

        {error && <p className="form-error" role="alert">{error}</p>}

        <div className={styles.filterBar} aria-label="Payment filters">
          <label className={styles.search}>
            Search
            <input
              aria-label="Search payments"
              value={query}
              placeholder="Invoice ID, Sale ID, lead, or company"
              onChange={(event) => setQuery(event.target.value)}
            />
          </label>
          <label>
            Payment Status
            <select
              aria-label="Payment status"
              value={paymentStatus}
              onChange={(event) => setPaymentStatus(event.target.value)}
            >
              <option value="">All statuses</option>
              {paymentStatuses.map((status) => (
                <option key={status.id} value={String(status.id)}>
                  {displayStatus(status.label)}
                </option>
              ))}
            </select>
          </label>
          <label>
            Payment Method
            <select
              aria-label="Payment method"
              value={paymentMethod}
              onChange={(event) => setPaymentMethod(event.target.value)}
            >
              <option value="">All methods</option>
              {paymentMethods.map((method) => (
                <option key={method} value={method}>{method}</option>
              ))}
            </select>
          </label>
          <label>
            From Date
            <input
              aria-label="From date"
              type="date"
              value={fromDate}
              onChange={(event) => setFromDate(event.target.value)}
            />
          </label>
          <label>
            To Date
            <input
              aria-label="To date"
              type="date"
              value={toDate}
              onChange={(event) => setToDate(event.target.value)}
            />
          </label>
          <button
            className={`table-action ${styles.clearButton}`}
            type="button"
            onClick={clearFilters}
          >
            Clear Filters
          </button>
        </div>

        <div
          className={`admin-dashboard-table-wrap ${styles.tableViewport}`}
          role="region"
          aria-label="Payments table"
          tabIndex={0}
        >
          <table>
            <thead>
              <tr>
                <th>Invoice ID</th>
                <th>Sale ID</th>
                <th>Lead / Company</th>
                <th>Product</th>
                <th>Sale Date</th>
                <th>Sale Amount</th>
                <th>Paid Amount</th>
                <th>Due Amount</th>
                <th>Payment Status</th>
                <th>Payment Method</th>
                <th>Sale Status</th>
              </tr>
            </thead>
            <tbody>
              {isLoading || error || filteredSales.length === 0 ? (
                <tr>
                  <td className="admin-dashboard-empty-cell" colSpan={11}>
                    {isLoading
                      ? "Loading payment records..."
                      : error
                        ? "Payment records could not be loaded."
                        : sales?.length === 0
                          ? "No payment records yet."
                          : "No sales match the selected search and filters."}
                  </td>
                </tr>
              ) : filteredSales.map((sale) => (
                <tr key={sale.sale_id}>
                  <td>{sale.invoice_id || "-"}</td>
                  <td>{sale.sale_id}</td>
                  <td>{displayLead(leadsById.get(sale.lead_id), sale.lead_id)}</td>
                  <td>{sale.product_name || "-"}</td>
                  <td>{formatDate(
                    sale.created_at,
                    isStandardizedTimestamp(sale.timestamp_metadata, "created_at"),
                  )}</td>
                  <td>{formatCurrency(numericValue(sale.sale_price))}</td>
                  <td>{formatCurrency(numericValue(sale.sale_paid))}</td>
                  <td>
                    {formatCurrency(
                      sale.sale_due !== ""
                        ? numericValue(sale.sale_due)
                        : numericValue(sale.sale_price) - numericValue(sale.sale_paid),
                    )}
                  </td>
                  <td>
                    {sale.payment_status ? (
                      <span className={`sales-badge payment-status-${sale.payment_status}`}>
                        {paymentStatusLabels.has(sale.payment_status)
                          ? displayStatus(paymentStatusLabels.get(sale.payment_status) ?? "")
                          : "-"}
                      </span>
                    ) : "-"}
                  </td>
                  <td>{sale.payment_method || "-"}</td>
                  <td>
                    {sale.sale_status ? (
                      <span className={`sales-badge sale-status-${sale.sale_status}`}>
                        {saleStatusLabels.has(sale.sale_status)
                          ? displayStatus(saleStatusLabels.get(sale.sale_status) ?? "")
                          : "-"}
                      </span>
                    ) : "-"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </article>
    </section>
  );
}
