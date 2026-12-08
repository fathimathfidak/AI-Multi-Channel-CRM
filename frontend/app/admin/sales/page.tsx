"use client";

import { FormEvent, useEffect, useId, useMemo, useRef, useState } from "react";
import {
  datetimeLocalToUtcIso,
  formatISTDateTime,
  getCurrentISTDateTimeLocal,
  isStandardizedTimestamp,
  toBrowserDateTimeLocal,
  toISTDateTimeLocal,
  TimestampMetadata,
} from "../../../lib/dateTime";
import styles from "./sales.module.css";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";

type StatusOption = { id: number; label: string };
type ProductOption = { id: number; label: string | null };
type LeadOption = { id: number; company: string | null; name: string | null };
type SalesPipeline = {
  total_leads: number;
  draft_sales: number;
  confirmed_sales: number;
  completed_sales: number;
  cancelled_sales: number;
};

type Sale = {
  sale_id: number;
  product_id: string;
  product_name: string | null;
  cost_price: string;
  lead_id: string;
  invoice_id: string;
  sale_price: string;
  sale_paid: string;
  sale_due: string;
  sale_tax: string;
  sale_discount: string;
  sale_status: string;
  payment_status: string;
  payment_method: string;
  description: string;
  created_at: string;
  created_by: string;
  timestamp_metadata?: TimestampMetadata;
};

type SaleForm = Omit<Sale, "sale_id" | "product_name" | "cost_price" | "invoice_id" | "created_at" | "created_by" | "timestamp_metadata">;

const blankForm: SaleForm = {
  product_id: "",
  lead_id: "",
  sale_price: "",
  sale_paid: "",
  sale_due: "",
  sale_tax: "",
  sale_discount: "",
  sale_status: "",
  payment_status: "",
  payment_method: "",
  description: "",
};

function statusLabel(value: string, options: StatusOption[]) {
  return options.find((option) => String(option.id) === value)?.label ?? value;
}

function displayStatus(label: string) {
  return label.replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function displaySaleStatus(id: number, label: string) {
  if (id === 3) return "Won";
  if (id === 4) return "Lost";
  return displayStatus(label);
}

function authHeaders() {
  return { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` };
}

function formatDate(value: string, standardized = false) {
  if (standardized) return formatISTDateTime(value);
  return new Intl.DateTimeFormat("en", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value));
}

function saleDateTimeForForm(sale: Sale) {
  return isStandardizedTimestamp(sale.timestamp_metadata, "created_at")
    ? toISTDateTimeLocal(sale.created_at)
    : toBrowserDateTimeLocal(sale.created_at);
}

function money(value: string) {
  return value ? Number(value).toLocaleString("en-US", { minimumFractionDigits: 2 }) : "-";
}

type SearchableSaleOption = {
  id: number;
  label: string;
  searchText: string;
};

function SearchableSaleField({
  label,
  searchLabel,
  emptyMessage,
  testId,
  options,
  value,
  onChange,
  required = false,
  error,
}: {
  label: string;
  searchLabel: string;
  emptyMessage: string;
  testId: string;
  options: SearchableSaleOption[];
  value: string;
  onChange: (value: string) => void;
  required?: boolean;
  error?: string;
}) {
  const [isOpen, setIsOpen] = useState(false);
  const [search, setSearch] = useState("");
  const fieldId = useId();
  const fieldRef = useRef<HTMLDivElement>(null);
  const selected = options.find((option) => String(option.id) === value);
  const normalizedSearch = search.trim().toLowerCase();
  const matches = options.filter((option) =>
    option.searchText.toLowerCase().includes(normalizedSearch),
  );

  useEffect(() => {
    if (!isOpen) return;
    function closeOnOutsidePointer(event: PointerEvent) {
      if (
        event.target instanceof Node &&
        !fieldRef.current?.contains(event.target)
      ) {
        setIsOpen(false);
        setSearch("");
      }
    }
    document.addEventListener("pointerdown", closeOnOutsidePointer);
    return () =>
      document.removeEventListener("pointerdown", closeOnOutsidePointer);
  }, [isOpen]);

  function close() {
    setIsOpen(false);
    setSearch("");
  }

  return (
    <div
      className={styles.searchableField}
      ref={fieldRef}
      onKeyDown={(event) => {
        if (event.key === "Escape" && isOpen) close();
      }}
    >
      <span className={styles.searchableLabel} id={`${fieldId}-label`}>
        {label}
        {required ? " *" : ""}
      </span>
      <div className={styles.searchableControl}>
        <button
          type="button"
          className={styles.searchableTrigger}
          aria-labelledby={`${fieldId}-label ${fieldId}-value`}
          aria-haspopup="listbox"
          aria-expanded={isOpen}
          aria-controls={`${fieldId}-options`}
          aria-required={required}
          aria-invalid={Boolean(error)}
          aria-describedby={error ? `${fieldId}-error` : undefined}
          data-testid={`${testId}-trigger`}
          data-selected-value={value}
          onClick={() => {
            if (isOpen) {
              close();
            } else {
              setSearch("");
              setIsOpen(true);
            }
          }}
        >
          <span id={`${fieldId}-value`}>
            {selected?.label ?? `Select ${label.toLowerCase()}`}
          </span>
          <svg aria-hidden="true" viewBox="0 0 20 20">
            <path d="m5 7 5 5 5-5" />
          </svg>
        </button>
        {error ? (
          <span
            className={styles.searchableError}
            id={`${fieldId}-error`}
            role="alert"
          >
            {error}
          </span>
        ) : null}
        {isOpen ? (
          <div className={styles.searchablePanel}>
            <input
              type="search"
              className={styles.searchableInput}
              aria-label={searchLabel}
              autoComplete="off"
              autoFocus
              placeholder={`Search ${label.toLowerCase()}`}
              data-testid={`${testId}-search`}
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
            <div
              className={styles.searchableOptions}
              id={`${fieldId}-options`}
              role="listbox"
              aria-label={`${label} results`}
            >
              {matches.length === 0 ? (
                <p
                  className={styles.searchableEmpty}
                  role="status"
                  data-testid={`${testId}-empty`}
                >
                  {emptyMessage}
                </p>
              ) : (
                matches.map((option) => (
                  <button
                    type="button"
                    role="option"
                    aria-selected={String(option.id) === value}
                    className={styles.searchableOption}
                    data-testid={`${testId}-option-${option.id}`}
                    key={option.id}
                    onClick={() => {
                      onChange(String(option.id));
                      close();
                    }}
                  >
                    {option.label}
                  </button>
                ))
              )}
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}

export default function AdminSales() {
  const [sales, setSales] = useState<Sale[]>([]);
  const [salesPipeline, setSalesPipeline] = useState<SalesPipeline | null>(null);
  const [pipelineLoading, setPipelineLoading] = useState(true);
  const [pipelineError, setPipelineError] = useState("");
  const [products, setProducts] = useState<ProductOption[]>([]);
  const [leads, setLeads] = useState<LeadOption[]>([]);
  const [saleStatuses, setSaleStatuses] = useState<StatusOption[]>([]);
  const [paymentStatuses, setPaymentStatuses] = useState<StatusOption[]>([]);
  const [form, setForm] = useState<SaleForm>(blankForm);
  const [leadError, setLeadError] = useState("");
  const [productError, setProductError] = useState("");
  const [saleDateTime, setSaleDateTime] = useState("");
  const [editingSaleId, setEditingSaleId] = useState<number | null>(null);
  const [isFormOpen, setIsFormOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [saleStatus, setSaleStatus] = useState("");
  const [paymentStatus, setPaymentStatus] = useState("");
  const [paymentMethod, setPaymentMethod] = useState("");
  const [notice, setNotice] = useState("");
  const [pageError, setPageError] = useState("");
  const [formError, setFormError] = useState("");
  const [isSaving, setIsSaving] = useState(false);

  async function loadSales() {
    const response = await fetch(`${apiUrl}/admin/sales`, { headers: authHeaders() });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || "Sales could not be loaded.");
    setSales(data.sales as Sale[]);
  }

  async function loadSalesPipeline() {
    setPipelineLoading(true);
    setPipelineError("");
    try {
      const response = await fetch(`${apiUrl}/admin/sales/pipeline`, {
        headers: authHeaders(),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data.detail || "Sales pipeline could not be loaded.");
      }
      setSalesPipeline(data as SalesPipeline);
    } catch (error) {
      setSalesPipeline(null);
      setPipelineError(
        error instanceof Error
          ? error.message
          : "Sales pipeline could not be loaded.",
      );
    } finally {
      setPipelineLoading(false);
    }
  }

  useEffect(() => {
    async function loadPageData() {
      const [salesResponse, optionsResponse] = await Promise.all([
        fetch(`${apiUrl}/admin/sales`, { headers: authHeaders() }),
        fetch(`${apiUrl}/admin/sales/options`, { headers: authHeaders() }),
      ]);
      const [salesData, optionsData] = await Promise.all([
        salesResponse.json().catch(() => ({})),
        optionsResponse.json().catch(() => ({})),
      ]);
      if (!salesResponse.ok) throw new Error(salesData.detail || "Sales could not be loaded.");
      if (!optionsResponse.ok) throw new Error(optionsData.detail || "Sale form options could not be loaded.");
      setSales(salesData.sales as Sale[]);
      setProducts(optionsData.products as ProductOption[]);
      setLeads(optionsData.leads as LeadOption[]);
      setSaleStatuses(optionsData.sale_statuses as StatusOption[]);
      setPaymentStatuses(optionsData.payment_statuses as StatusOption[]);
    }
    loadPageData().catch((error: unknown) => {
      setPageError(error instanceof Error ? error.message : "Sales could not be loaded.");
    });
    void loadSalesPipeline();
  }, []);

  const filteredSales = useMemo(() => {
    const search = query.trim().toLowerCase();
    return sales.filter((sale) => {
      const matchesSearch = !search || Object.values(sale).some((value) => String(value).toLowerCase().includes(search));
      return matchesSearch
        && (!saleStatus || sale.sale_status === saleStatus)
        && (!paymentStatus || sale.payment_status === paymentStatus)
        && (!paymentMethod || sale.payment_method === paymentMethod);
    });
  }, [paymentMethod, paymentStatus, query, saleStatus, sales]);

  const paymentMethods = Array.from(new Set(sales.map((sale) => sale.payment_method).filter(Boolean)));
  const leadOptions = useMemo(
    () =>
      leads.map((lead) => ({
        id: lead.id,
        label: lead.company || lead.name || `Lead #${lead.id}`,
        searchText: lead.name ?? "",
      })),
    [leads],
  );
  const productOptions = useMemo(
    () =>
      products.map((product) => ({
        id: product.id,
        label: product.label || `Product #${product.id}`,
        searchText: product.label ?? "",
      })),
    [products],
  );
  const leadNames = useMemo(
    () => new Map(leads.map((lead) => [String(lead.id), lead.name])),
    [leads],
  );

  function openCreate() {
    setEditingSaleId(null);
    setLeadError("");
    setProductError("");
    setSaleDateTime(getCurrentISTDateTimeLocal());
    setForm({
      ...blankForm,
      sale_status: String(saleStatuses[0]?.id ?? ""),
      payment_status: String(paymentStatuses[0]?.id ?? ""),
    });
    setFormError("");
    setNotice("");
    setIsFormOpen(true);
  }

  function openEdit(sale: Sale) {
    const {
      sale_id: _saleId,
      product_name: _productName,
      cost_price: _costPrice,
      invoice_id: _invoiceId,
      created_at: _createdAt,
      created_by: _createdBy,
      timestamp_metadata: _timestampMetadata,
      ...values
    } = sale;
    setEditingSaleId(sale.sale_id);
    setLeadError("");
    setProductError("");
    setSaleDateTime(saleDateTimeForForm(sale));
    setForm(values);
    setNotice("");
    setIsFormOpen(true);
  }

  function updateField(field: keyof SaleForm, value: string) {
    setForm((current) => ({ ...current, [field]: value }));
  }

  async function saveSale(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError("");
    setLeadError(form.lead_id ? "" : "Select a lead.");
    setProductError(form.product_id ? "" : "Select a product.");
    if (!form.lead_id || !form.product_id) return;
    let selectedCreatedAt: string;
    try {
      selectedCreatedAt = datetimeLocalToUtcIso(saleDateTime);
    } catch (error) {
      setFormError(error instanceof Error ? error.message : "Enter a valid Sale Date & Time.");
      return;
    }

    const salePayload = {
      ...form,
      product_id: Number(form.product_id),
      lead_id: Number(form.lead_id),
      sale_status: Number(form.sale_status),
      payment_status: Number(form.payment_status),
      sale_paid: form.sale_paid || null,
      sale_due: form.sale_due || null,
      sale_tax: form.sale_tax || null,
      sale_discount: form.sale_discount || null,
      payment_method: form.payment_method || null,
      description: form.description || null,
    };

    if (editingSaleId !== null) {
      const previous = sales.find((item) => item.sale_id === editingSaleId);
      const dateChanged = previous
        ? saleDateTime !== saleDateTimeForForm(previous)
        : true;
      const updatePayload: Record<string, unknown> = { ...salePayload };
      if (dateChanged) updatePayload.created_at = selectedCreatedAt;

      setIsSaving(true);
      try {
        const response = await fetch(`${apiUrl}/admin/sales/${editingSaleId}`, {
          method: "PATCH",
          headers: { ...authHeaders(), "Content-Type": "application/json" },
          body: JSON.stringify(updatePayload),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || "Sale could not be updated.");
        setIsFormOpen(false);
        setNotice("Sale updated.");
        try {
          await loadSales();
        } catch (error) {
          setPageError(error instanceof Error ? error.message : "Sales could not be refreshed.");
        }
        void loadSalesPipeline();
      } catch (error) {
        setFormError(error instanceof Error ? error.message : "Sale could not be updated.");
      } finally {
        setIsSaving(false);
      }
      return;
    }

    setIsSaving(true);
    try {
      const response = await fetch(`${apiUrl}/admin/sales`, {
        method: "POST",
        headers: { ...authHeaders(), "Content-Type": "application/json" },
        body: JSON.stringify({
          ...salePayload,
          created_at: selectedCreatedAt,
        }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || "Sale could not be saved.");
      setIsFormOpen(false);
      setNotice("Sale saved.");
      try {
        await loadSales();
      } catch (error) {
        setPageError(error instanceof Error ? error.message : "Sales could not be refreshed.");
      }
      void loadSalesPipeline();
    } catch (error) {
      setFormError(error instanceof Error ? error.message : "Sale could not be saved.");
    } finally {
      setIsSaving(false);
    }
  }

  function deleteSale(sale: Sale) {
    if (!window.confirm(`Delete sale ${sale.sale_id}?`)) return;
    setSales((current) => current.filter((item) => item.sale_id !== sale.sale_id));
    setNotice("Sale removed from this view.");
  }

  return (
    <section className="leads-content sales-content">
      {!isFormOpen && <>
      <div className="leads-header sales-page-header">
        <div>
          <p className="eyebrow">Admin workspace / Revenue</p>
          <h1>Sales</h1>
          <p className="intro">Track sales transactions, payment progress, and customer revenue in one place.</p>
        </div>
        <button className="submit-button" type="button" onClick={openCreate}>+ Add Sale</button>
      </div>

      <section className="admin-sales-pipeline" aria-labelledby="sales-pipeline-heading">
        <div className="admin-sales-pipeline-heading">
          <h2 id="sales-pipeline-heading">Sales Pipeline</h2>
        </div>
        {pipelineError ? <p className="admin-sales-pipeline-error" role="alert">{pipelineError}</p> : null}
        {pipelineLoading ? (
          <p className="admin-sales-pipeline-state" role="status">Loading sales pipeline...</p>
        ) : salesPipeline ? (
          <div className="admin-sales-pipeline-grid">
            {[
              { label: "Total Leads", value: salesPipeline.total_leads },
              { label: "Draft", value: salesPipeline.draft_sales },
              { label: "Confirmed", value: salesPipeline.confirmed_sales },
              { label: "Won", value: salesPipeline.completed_sales },
              { label: "Lost", value: salesPipeline.cancelled_sales },
            ].map((metric) => (
              <article className="admin-sales-pipeline-metric" key={metric.label}>
                <span>{metric.label}</span>
                <strong>{metric.value.toLocaleString("en-IN")}</strong>
              </article>
            ))}
          </div>
        ) : null}
      </section>

      {notice && <p className="success-message" role="status">{notice}</p>}
      {pageError && <p className="form-error" role="alert">{pageError}</p>}

      <div className="sales-filter-bar" aria-label="Sales filters">
        <label className="sales-search">Search<input value={query} placeholder="Search sales, invoices, leads..." onChange={(event) => setQuery(event.target.value)} /></label>
        <label>Sale Status<select value={saleStatus} onChange={(event) => setSaleStatus(event.target.value)}><option value="">All statuses</option>{saleStatuses.map((status) => <option key={status.id} value={String(status.id)}>{displaySaleStatus(status.id, status.label)}</option>)}</select></label>
        <label>Payment Status<select value={paymentStatus} onChange={(event) => setPaymentStatus(event.target.value)}><option value="">All statuses</option>{paymentStatuses.map((status) => <option key={status.id} value={String(status.id)}>{displayStatus(status.label)}</option>)}</select></label>
        <label>Payment Method<select value={paymentMethod} onChange={(event) => setPaymentMethod(event.target.value)}><option value="">All methods</option>{paymentMethods.map((method) => <option key={method} value={method}>{method}</option>)}</select></label>
      </div>

      <div className="sales-table-heading"><span>{filteredSales.length} {filteredSales.length === 1 ? "sale" : "sales"}</span><span className="sales-ui-note">Local preview</span></div>
      <div className={styles.tableWrap} role="region" aria-label="Sales table">
        <table className={styles.table}>
          <colgroup>
            <col className={styles.idColumn} />
            <col className={styles.productColumn} />
            <col className={styles.costColumn} />
            <col className={styles.leadColumn} />
            <col className={styles.invoiceColumn} />
            <col className={styles.salePriceColumn} />
            <col className={styles.paidColumn} />
            <col className={styles.dueColumn} />
            <col className={styles.taxColumn} />
            <col className={styles.statusColumn} />
            <col className={styles.paymentColumn} />
            <col className={styles.actionsColumn} />
          </colgroup>
          <thead>
            <tr>
              <th scope="col">ID</th>
              <th scope="col">Product</th>
              <th scope="col">Cost Price</th>
              <th scope="col">Lead</th>
              <th scope="col">Invoice ID</th>
              <th scope="col">Sale Price</th>
              <th scope="col">Paid</th>
              <th scope="col">Due</th>
              <th scope="col">Tax</th>
              <th scope="col">Status</th>
              <th scope="col">Payment</th>
              <th scope="col">Actions</th>
            </tr>
          </thead>
          <tbody>
            {filteredSales.length === 0 ? <tr><td className={styles.emptyCell} colSpan={12}>No sales available</td></tr> : filteredSales.map((sale) => (
              <tr key={sale.sale_id}>
                <td className={styles.idCell}>
                  <strong>{sale.sale_id}</strong>
                  <time dateTime={sale.created_at}>{formatDate(
                    sale.created_at,
                    sale.timestamp_metadata?.created_at === "utc-v1",
                  )}</time>
                </td>
                <td>{sale.product_name || "-"}</td>
                <td>{money(sale.cost_price)}</td>
                <td>{leadNames.get(sale.lead_id) || "-"}</td>
                <td>{sale.invoice_id || "-"}</td>
                <td>{money(sale.sale_price)}</td>
                <td>{money(sale.sale_paid)}</td>
                <td>{money(sale.sale_due)}</td>
                <td>{money(sale.sale_tax)}</td>
                <td>
                  <span className={`${styles.statusBadge} sale-status-${sale.sale_status}`}>
                    {displaySaleStatus(Number(sale.sale_status), statusLabel(sale.sale_status, saleStatuses))}
                  </span>
                </td>
                <td>
                  <div className={styles.paymentCell}>
                    <span className={`${styles.statusBadge} payment-status-${sale.payment_status}`}>
                      {displayStatus(statusLabel(sale.payment_status, paymentStatuses))}
                    </span>
                    <span>{sale.payment_method || "-"}</span>
                  </div>
                </td>
                <td>
                  <div className={styles.actionsCell}>
                    <button
                      className={styles.actionButton}
                      type="button"
                      aria-label={`Edit sale ${sale.sale_id}`}
                      title={`Edit sale ${sale.sale_id}`}
                      onClick={() => openEdit(sale)}
                    >
                      <svg aria-hidden="true" viewBox="0 0 24 24">
                        <path d="m15 5 4 4M4 20h4L19 9a2.1 2.1 0 0 0-4-4L4 16v4Z" />
                      </svg>
                    </button>
                    <button
                      className={`${styles.actionButton} ${styles.deleteButton}`}
                      type="button"
                      aria-label={`Delete sale ${sale.sale_id}`}
                      title={`Delete sale ${sale.sale_id}`}
                      onClick={() => deleteSale(sale)}
                    >
                      <svg aria-hidden="true" viewBox="0 0 24 24">
                        <path d="M4 7h16M10 11v6M14 11v6M6 7l1 14h10l1-14M9 7V4h6v3" />
                      </svg>
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      </>}

      {isFormOpen && <div className={`modal-backdrop ${styles.salesFormBackdrop}`} role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget && !isSaving) setIsFormOpen(false); }}>
        <form className="edit-modal sales-form" onSubmit={saveSale}>
          <div className="modal-heading"><div><p className="eyebrow">Revenue workspace</p><h2>{editingSaleId ? "Edit sale" : "Add sale"}</h2></div></div>
          <div className="edit-grid">
            <SearchableSaleField
              label="Lead"
              searchLabel="Search leads by name"
              emptyMessage="No leads match that name."
              testId="sales-lead"
              options={leadOptions}
              value={form.lead_id}
              onChange={(value) => {
                updateField("lead_id", value);
                setLeadError("");
              }}
              required
              error={leadError}
            />
            <SearchableSaleField
              label="Product"
              searchLabel="Search products by name"
              emptyMessage="No products match that name."
              testId="sales-product"
              options={productOptions}
              value={form.product_id}
              onChange={(value) => {
                updateField("product_id", value);
                setProductError("");
              }}
              required
              error={productError}
            />
            <label>Sale Price<input type="number" min="0" step="0.01" value={form.sale_price} onChange={(event) => updateField("sale_price", event.target.value)} required /></label>
            <label>Sale Date &amp; Time<input type="datetime-local" value={saleDateTime} onChange={(event) => setSaleDateTime(event.target.value)} required /></label>
            <label>Paid<input type="number" min="0" step="0.01" value={form.sale_paid} onChange={(event) => updateField("sale_paid", event.target.value)} /></label>
            <label>Due<input type="number" min="0" step="0.01" value={form.sale_due} onChange={(event) => updateField("sale_due", event.target.value)} /></label>
            <label>Tax<input type="number" min="0" step="0.01" value={form.sale_tax} onChange={(event) => updateField("sale_tax", event.target.value)} /></label>
            <label>Discount<input type="number" min="0" step="0.01" value={form.sale_discount} onChange={(event) => updateField("sale_discount", event.target.value)} /></label>
            <label>Sale Status<select value={form.sale_status} onChange={(event) => updateField("sale_status", event.target.value)} required><option value="">Select a status</option>{saleStatuses.map((status) => <option key={status.id} value={String(status.id)}>{displaySaleStatus(status.id, status.label)}</option>)}</select></label>
            <label>Payment Status<select value={form.payment_status} onChange={(event) => updateField("payment_status", event.target.value)} required><option value="">Select a status</option>{paymentStatuses.map((status) => <option key={status.id} value={String(status.id)}>{displayStatus(status.label)}</option>)}</select></label>
            <label>Payment Method<select value={form.payment_method} onChange={(event) => updateField("payment_method", event.target.value)}><option value="">Select a payment method</option><option value="Cash">Cash</option><option value="Card">Card</option><option value="UPI">UPI</option><option value="Bank Transfer">Bank Transfer</option></select></label>
            <label className="edit-message">Description<textarea value={form.description} placeholder="Add a short description" onChange={(event) => updateField("description", event.target.value)} /></label>
          </div>
          {formError && <p className="form-error" role="alert">{formError}</p>}
          <div className="modal-actions"><button className="modal-cancel" type="button" disabled={isSaving} onClick={() => setIsFormOpen(false)}>Cancel</button><button className="submit-button" type="submit" disabled={isSaving}>{isSaving ? "Saving..." : editingSaleId ? "Save changes" : "Add Sale"}</button></div>
        </form>
      </div>}
    </section>
  );
}
