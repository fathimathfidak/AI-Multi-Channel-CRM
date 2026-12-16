"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  formatISTTaskDateTime,
  formatLegacyTaskDateTime,
  isStandardizedTimestamp,
  TimestampMetadata,
} from "../../../lib/dateTime";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";
const pageSize = 50;
const leadNamePattern = /^\p{L}+(?: +\p{L}+)*$/u;

type User = {
  first_name: string;
  last_name?: string | null;
  email: string;
};

type Lead = {
  lead_id: number;
  company: string | null;
  name: string | null;
  email: string | null;
  phone: string | null;
  assigned_to_salesperson_id: number | null;
  assigned_to_name: string | null;
  assigned_to_is_active: boolean | null;
  source: string | null;
  market_source_id: number | null;
  message: string | null;
  campaign_id: string | null;
  location: string | null;
  priority_id: number | null;
  priority: string | null;
  created_at: string;
  updated_at: string;
  timestamp_metadata?: TimestampMetadata;
};

type LeadsResponse = {
  leads: Lead[];
  current_page: number;
  page_size: number;
  total_count: number;
  total_pages: number;
  has_next: boolean;
  has_previous: boolean;
};

type LookupOption = { id: number; name: string };
type SalesPersonOption = {
  user_id: number;
  first_name: string;
  last_name: string | null;
};

function formatLeadDate(value: string, metadata?: TimestampMetadata) {
  return isStandardizedTimestamp(metadata, "created_at")
    ? formatISTTaskDateTime(value)
    : formatLegacyTaskDateTime(value);
}

function buildAdminLeadsQuery(
  page: number,
  search: string,
  marketSourceId: string,
  priorityId: string,
  fromDate: string,
  toDate: string,
  assignmentFilter: string,
) {
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  });
  if (search) params.set("search", search);
  if (marketSourceId) params.set("market_source_id", marketSourceId);
  if (priorityId) params.set("priority_id", priorityId);
  if (fromDate) params.set("from_date", fromDate);
  if (toDate) params.set("to_date", toDate);
  if (assignmentFilter === "assigned" || assignmentFilter === "unassigned") {
    params.set("assignment_status", assignmentFilter);
  } else if (assignmentFilter.startsWith("salesperson:")) {
    params.set("salesperson_id", assignmentFilter.slice("salesperson:".length));
  }
  return params.toString();
}

type EditValues = {
  lead_id: number;
  name: string;
  company: string;
  email: string;
  phone: string;
  market_source_id: string;
  message: string;
  campaign_id: string;
  location: string;
  priority_id: string;
};

type CreateValues = {
  name: string;
  company: string;
  email: string;
  phone: string;
  message: string;
  campaign_id: string;
  location: string;
  priority_id: string;
};

const manualLeadSourceName = "Manual Lead imports";

export default function AdminLeads() {
  const router = useRouter();
  const [result, setResult] = useState<LeadsResponse | null>(null);
  const [page, setPage] = useState(1);
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [marketSourceId, setMarketSourceId] = useState("");
  const [priorityId, setPriorityId] = useState("");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const [assignmentFilter, setAssignmentFilter] = useState("all");
  const [error, setError] = useState("");
  const [filterOptionsError, setFilterOptionsError] = useState("");
  const [isLoading, setIsLoading] = useState(true);
  const [editingLead, setEditingLead] = useState<EditValues | null>(null);
  const [viewingMessage, setViewingMessage] = useState<
    Pick<Lead, "lead_id" | "name" | "message"> | null
  >(null);
  const messageTriggerRef = useRef<HTMLButtonElement | null>(null);
  const messageCloseButtonRef = useRef<HTMLButtonElement | null>(null);
  const wasViewingMessageRef = useRef(false);
  const [createValues, setCreateValues] = useState<CreateValues | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const [marketSources, setMarketSources] = useState<LookupOption[]>([]);
  const [priorities, setPriorities] = useState<LookupOption[]>([]);
  const [salesPersons, setSalesPersons] = useState<SalesPersonOption[]>([]);
  const [saveError, setSaveError] = useState("");
  const [isSaving, setIsSaving] = useState(false);
  const [isCreating, setIsCreating] = useState(false);
  const [successMessage, setSuccessMessage] = useState("");
  const hasOpenLeadForm = editingLead !== null || createValues !== null;

  useEffect(() => {
    const timeout = window.setTimeout(() => setSearch(searchInput.trim()), 300);
    return () => window.clearTimeout(timeout);
  }, [searchInput]);

  useEffect(() => {
    if (!["Lead updated successfully.", "Lead created successfully."].includes(successMessage)) return;
    const timeout = window.setTimeout(() => setSuccessMessage(""), 3000);
    return () => window.clearTimeout(timeout);
  }, [successMessage]);

  useEffect(() => {
    if (!viewingMessage) {
      if (wasViewingMessageRef.current) {
        wasViewingMessageRef.current = false;
        messageTriggerRef.current?.focus();
      }
      return;
    }

    wasViewingMessageRef.current = true;
    messageCloseButtonRef.current?.focus();
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setViewingMessage(null);
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [viewingMessage]);

  useEffect(() => {
    const token = sessionStorage.getItem("access_token");
    if (!token) {
      router.replace("/");
      return;
    }

    let cancelled = false;
    setIsLoading(true);
    const query = buildAdminLeadsQuery(
      page,
      search,
      marketSourceId,
      priorityId,
      fromDate,
      toDate,
      assignmentFilter,
    );
    fetch(`${apiUrl}/admin/leads?${query}`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then(async (leadsResponse) => {
        if (!leadsResponse.ok) throw new Error("Unable to load leads");
        const leadsResult = await leadsResponse.json();
        if (!cancelled) {
          setResult(leadsResult);
          setError("");
        }
      })
      .catch(() => {
        if (!cancelled) {
          setError("The leads could not be loaded. Please try again.");
        }
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [
    assignmentFilter,
    fromDate,
    marketSourceId,
    page,
    priorityId,
    refreshKey,
    router,
    search,
    toDate,
  ]);

  useEffect(() => {
    let cancelled = false;
    const token = sessionStorage.getItem("access_token");
    if (!token) {
      router.replace("/");
      return;
    }

    fetch(`${apiUrl}/admin/lead-options`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then(async (response) => {
        if (!response.ok) throw new Error("Unable to load lead filter options");
        return response.json();
      })
      .then((optionsResult) => {
        if (cancelled) return;
        setMarketSources(optionsResult.market_sources.map(
          (item: { market_source_id: number; name: string }) => ({
            id: item.market_source_id,
            name: item.name,
          }),
        ));
        setPriorities(optionsResult.priorities.map(
          (item: { priority_id: number; name: string }) => ({
            id: item.priority_id,
            name: item.name,
          }),
        ));
        setSalesPersons(optionsResult.sales_persons);
        setFilterOptionsError("");
      })
      .catch(() => {
        if (!cancelled) {
          setFilterOptionsError("Lead filter options could not be loaded.");
        }
      });

    return () => {
      cancelled = true;
    };
  }, [router]);

  useEffect(() => {
    let cancelled = false;
    let requestInFlight = false;

    const refreshLeads = async () => {
      if (
        cancelled
        || requestInFlight
        || hasOpenLeadForm
        || document.visibilityState !== "visible"
      ) return;
      requestInFlight = true;
      try {
        const token = sessionStorage.getItem("access_token");
        if (!token) {
          router.replace("/");
          return;
        }
        const query = buildAdminLeadsQuery(
          page,
          search,
          marketSourceId,
          priorityId,
          fromDate,
          toDate,
          assignmentFilter,
        );
        const response = await fetch(`${apiUrl}/admin/leads?${query}`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (!response.ok) throw new Error("Unable to refresh leads");
        const updatedResult = (await response.json()) as LeadsResponse;
        if (!cancelled) {
          setResult(updatedResult);
          setError("");
        }
      } catch {
        if (!cancelled) setError("The leads could not be refreshed. Please try again.");
      } finally {
        requestInFlight = false;
      }
    };

    const refreshInterval = window.setInterval(() => {
      void refreshLeads();
    }, 5000);
    const refreshOnFocus = () => void refreshLeads();
    const refreshWhenVisible = () => {
      if (document.visibilityState === "visible") void refreshLeads();
    };
    window.addEventListener("focus", refreshOnFocus);
    document.addEventListener("visibilitychange", refreshWhenVisible);

    return () => {
      cancelled = true;
      window.clearInterval(refreshInterval);
      window.removeEventListener("focus", refreshOnFocus);
      document.removeEventListener("visibilitychange", refreshWhenVisible);
    };
  }, [
    assignmentFilter,
    fromDate,
    hasOpenLeadForm,
    marketSourceId,
    page,
    priorityId,
    router,
    search,
    toDate,
  ]);

  function clearFilters() {
    setSearchInput("");
    setSearch("");
    setMarketSourceId("");
    setPriorityId("");
    setFromDate("");
    setToDate("");
    setAssignmentFilter("all");
    setPage(1);
  }

  function openEditor(lead: Lead) {
    setSaveError("");
    setSuccessMessage("");
    setEditingLead({
      lead_id: lead.lead_id,
      name: lead.name || "",
      company: lead.company || "",
      email: lead.email || "",
      phone: lead.phone || "",
      market_source_id: lead.market_source_id?.toString() || "",
      message: lead.message || "",
      campaign_id: lead.campaign_id || "",
      location: lead.location || "",
      priority_id: lead.priority_id?.toString() || "",
    });
  }

  function updateField(field: keyof EditValues, value: string) {
    setEditingLead((current) => current ? { ...current, [field]: value } : current);
  }

  async function saveLead(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editingLead) return;
    setSaveError("");
    const leadName = editingLead.name.trim();
    if (leadName && !leadNamePattern.test(leadName)) {
      setSaveError("Please enter a valid lead name using letters only.");
      return;
    }
    setIsSaving(true);
    const token = sessionStorage.getItem("access_token");
    try {
      const response = await fetch(`${apiUrl}/admin/leads/${editingLead.lead_id}`, {
        method: "PATCH",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({
          name: leadName || null,
          company: editingLead.company || null,
          email: editingLead.email || null,
          phone: editingLead.phone || null,
          market_source_id: editingLead.market_source_id ? Number(editingLead.market_source_id) : null,
          message: editingLead.message || null,
          campaign_id: editingLead.campaign_id || null,
          location: editingLead.location || null,
          priority_id: editingLead.priority_id ? Number(editingLead.priority_id) : null,
        }),
      });
      if (!response.ok) throw new Error("Unable to save lead");
      setEditingLead(null);
      setSuccessMessage("Lead updated successfully.");
      setResult((current) => current ? {
        ...current,
        leads: current.leads.map((lead) => lead.lead_id === editingLead.lead_id ? {
          ...lead,
          name: leadName || null,
          company: editingLead.company || null,
          email: editingLead.email || null,
          phone: editingLead.phone || null,
          market_source_id: editingLead.market_source_id ? Number(editingLead.market_source_id) : null,
          source: marketSources.find((item) => item.id === Number(editingLead.market_source_id))?.name || null,
          message: editingLead.message || null,
          campaign_id: editingLead.campaign_id || null,
          location: editingLead.location || null,
          priority_id: editingLead.priority_id ? Number(editingLead.priority_id) : null,
          priority: priorities.find((item) => item.id === Number(editingLead.priority_id))?.name || null,
        } : lead),
      } : current);
    } catch {
      setSaveError("The lead could not be saved. Please try again.");
    } finally {
      setIsSaving(false);
    }
  }

  function openCreateForm() {
    setSaveError("");
    setSuccessMessage("");
    setCreateValues({
      name: "",
      company: "",
      email: "",
      phone: "",
      message: "",
      campaign_id: "",
      location: "",
      priority_id: "",
    });
  }

  async function createLead(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!createValues) return;
    setSaveError("");
    const leadName = createValues.name.trim();
    if (!leadNamePattern.test(leadName)) {
      setSaveError("Please enter a valid lead name using letters only.");
      return;
    }

    setIsCreating(true);
    const token = sessionStorage.getItem("access_token");
    try {
      const response = await fetch(`${apiUrl}/admin/leads`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({
          name: leadName,
          company: createValues.company.trim() || null,
          email: createValues.email.trim() || null,
          phone: createValues.phone.trim() || null,
          message: createValues.message.trim() || null,
          campaign_id: createValues.campaign_id.trim() || null,
          location: createValues.location.trim() || null,
          priority_id: createValues.priority_id ? Number(createValues.priority_id) : null,
        }),
      });
      if (!response.ok) throw new Error("Unable to create lead");
      setCreateValues(null);
      setSuccessMessage("Lead created successfully.");
      setPage(1);
      setRefreshKey((current) => current + 1);
    } catch {
      setSaveError("The lead could not be created. Please try again.");
    } finally {
      setIsCreating(false);
    }
  }

  async function deleteLead(lead: Lead) {
    if (!window.confirm(`Delete ${lead.name || "this lead"}?`)) return;
    const token = sessionStorage.getItem("access_token");
    try {
      const response = await fetch(`${apiUrl}/admin/leads/${lead.lead_id}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        throw new Error(
          typeof body?.detail === "string"
            ? body.detail
            : "The lead could not be deleted. Please try again.",
        );
      }
      setError("");
      setSuccessMessage("Lead deleted successfully.");
      if (result?.leads.length === 1 && page > 1) {
        setPage((current) => current - 1);
      } else {
        setResult((current) => current ? {
          ...current,
          leads: current.leads.filter((item) => item.lead_id !== lead.lead_id),
          total_count: current.total_count - 1,
          total_pages: Math.ceil((current.total_count - 1) / current.page_size),
        } : current);
      }
    } catch (deleteError) {
      setSuccessMessage("");
      setError(
        deleteError instanceof Error && deleteError.message
          ? deleteError.message
          : "The lead could not be deleted. Please try again.",
      );
    }
  }

  if (isLoading && !result) return <main className="loading-screen">Loading leads...</main>;
  const firstLead = result && result.total_count > 0 ? (result.current_page - 1) * result.page_size + 1 : 0;
  const lastLead = result ? Math.min(result.current_page * result.page_size, result.total_count) : 0;
  const hasActiveFilters = Boolean(
    searchInput.trim()
    || marketSourceId
    || priorityId
    || fromDate
    || toDate
    || assignmentFilter !== "all",
  );
  const countIsUpdating = isLoading || searchInput.trim() !== search;

  return (
    <>
    <section className="leads-content">
        <div className="leads-header">
          <div>
            <p className="eyebrow">Admin workspace</p>
            <h1>Leads</h1>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: "1rem" }}>
            <p className="lead-count" aria-live="polite">
              {countIsUpdating
                ? "Updating count…"
                : error
                  ? "Count unavailable"
                  : result
                    ? `${result.total_count} matching ${result.total_count === 1 ? "lead" : "leads"}`
                    : "Count unavailable"}
            </p>
            <button className="submit-button" type="button" onClick={openCreateForm}>+ Add Lead</button>
          </div>
        </div>
        {error && <p className="form-error" role="alert">{error}</p>}
        {filterOptionsError && <p className="form-error" role="alert">{filterOptionsError}</p>}
        {successMessage && <p className="success-message" role="status">{successMessage}</p>}
        <div className="lead-filter-panel" aria-label="Filter leads">
          <label className="lead-filter-search">
            Search leads
            <input
              type="search"
              value={searchInput}
              placeholder="Name, phone, email, or company"
              onChange={(event) => {
                setSearchInput(event.target.value);
                setPage(1);
              }}
            />
          </label>
          <label>
            Lead source
            <select
              value={marketSourceId}
              onChange={(event) => {
                setMarketSourceId(event.target.value);
                setPage(1);
              }}
            >
              <option value="">All sources</option>
              {marketSources.map((source) => (
                <option key={source.id} value={source.id}>{source.name}</option>
              ))}
            </select>
          </label>
          <label>
            Priority
            <select
              value={priorityId}
              onChange={(event) => {
                setPriorityId(event.target.value);
                setPage(1);
              }}
            >
              <option value="">All priorities</option>
              {priorities.map((priority) => (
                <option key={priority.id} value={priority.id}>{priority.name}</option>
              ))}
            </select>
          </label>
          <label>
            From date
            <input
              type="date"
              value={fromDate}
              max={toDate || undefined}
              onChange={(event) => {
                setFromDate(event.target.value);
                setPage(1);
              }}
            />
          </label>
          <label>
            To date
            <input
              type="date"
              value={toDate}
              min={fromDate || undefined}
              onChange={(event) => {
                setToDate(event.target.value);
                setPage(1);
              }}
            />
          </label>
          <label>
            Assignment
            <select
              value={assignmentFilter}
              onChange={(event) => {
                setAssignmentFilter(event.target.value);
                setPage(1);
              }}
            >
              <option value="all">All assignments</option>
              <option value="assigned">Assigned</option>
              <option value="unassigned">Unassigned</option>
              {salesPersons.length > 0 && (
                <optgroup label="Assigned salesperson">
                  {salesPersons.map((person) => (
                    <option key={person.user_id} value={`salesperson:${person.user_id}`}>
                      {[person.first_name, person.last_name].filter(Boolean).join(" ")
                        || `Salesperson ${person.user_id}`}
                    </option>
                  ))}
                </optgroup>
              )}
            </select>
          </label>
          <button
            className="lead-filter-reset"
            type="button"
            onClick={clearFilters}
            disabled={!hasActiveFilters}
          >
            Clear filters
          </button>
        </div>
        <div className="leads-table-wrap">
          <table className="leads-table">
            <thead>
              <tr>
                <th scope="col">ID</th>
                <th scope="col">Name</th>
                <th scope="col">Contacts</th>
                <th scope="col">Source</th>
                <th scope="col">Assigned To</th>
                <th scope="col">Priority</th>
                <th scope="col">Messages</th>
                <th scope="col">Actions</th>
              </tr>
            </thead>
            <tbody>
              {result?.leads.length === 0 ? (
                <tr><td colSpan={8}>No data available</td></tr>
              ) : result?.leads.map((lead) => (
                <tr
                  key={lead.lead_id}
                  onClick={() => router.push(`/admin/leads/${lead.lead_id}?tab=summary`)}
                  style={{ cursor: "pointer" }}
                >
                  <td className="lead-id">{lead.lead_id}</td>
                  <td className="lead-name-cell">
                    <span className="lead-name" title={lead.name || "Unnamed lead"}>
                      {lead.name || "Unnamed lead"}
                    </span>
                    {lead.company && (
                      <span className="lead-name-detail" title={lead.company}>
                        {lead.company}
                      </span>
                    )}
                    {lead.location && (
                      <span className="lead-name-detail" title={lead.location}>
                        {lead.location}
                      </span>
                    )}
                  </td>
                  <td className="lead-contacts">
                    {lead.phone && (
                      <span className="lead-contact-phone" title={lead.phone}>
                        {lead.phone}
                      </span>
                    )}
                    {lead.email && (
                      <span className="lead-contact-email lead-name-detail" title={lead.email}>
                        {lead.email}
                      </span>
                    )}
                    {!lead.phone && !lead.email && "-"}
                  </td>
                  <td className="lead-source">
                    <span title={lead.source || undefined}>{lead.source || "-"}</span>
                    <time className="lead-name-detail" dateTime={lead.created_at}>
                      {formatLeadDate(lead.created_at, lead.timestamp_metadata)}
                    </time>
                  </td>
                  <td className="lead-assigned-to">
                    {lead.assigned_to_salesperson_id === null
                      ? "Unassigned"
                      : (
                        <>
                          {lead.assigned_to_name || "Unknown"}
                          {lead.assigned_to_is_active === false && " (Inactive)"}
                        </>
                      )}
                  </td>
                  <td><span className={`priority priority-${lead.priority?.toLowerCase() || "unknown"}`}>{lead.priority || "-"}</span></td>
                  <td className="lead-message-cell">
                    <button
                      className="lead-message-link"
                      type="button"
                      aria-label={`View message for ${lead.name || "lead"}`}
                      onClick={(event) => {
                        event.stopPropagation();
                        messageTriggerRef.current = event.currentTarget;
                        setViewingMessage(lead);
                      }}
                    >
                      View message
                    </button>
                  </td>
                  <td className="lead-actions">
                    <button
                      className="table-action lead-icon-action"
                      type="button"
                      aria-label={`Edit ${lead.name || "lead"}`}
                      title={`Edit ${lead.name || "lead"}`}
                      onClick={(event) => {
                        event.stopPropagation();
                        router.push(`/admin/leads/${lead.lead_id}?tab=settings`);
                      }}
                    >
                      <svg aria-hidden="true" viewBox="0 0 24 24">
                        <path d="m15 5 4 4M4 20h4L19 9a2.1 2.1 0 0 0-4-4L4 16v4Z" />
                      </svg>
                    </button>
                    <button
                      className="table-action table-action-danger lead-icon-action"
                      type="button"
                      aria-label={`Delete ${lead.name || "lead"}`}
                      title={`Delete ${lead.name || "lead"}`}
                      onClick={(event) => {
                        event.stopPropagation();
                        deleteLead(lead);
                      }}
                    >
                      <svg aria-hidden="true" viewBox="0 0 24 24">
                        <path d="M4 7h16M10 11v6M14 11v6M6 7l1 14h10l1-14M9 7V4h6v3" />
                      </svg>
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="pagination" aria-label="Lead pagination">
          <span>{firstLead}-{lastLead} of {result?.total_count ?? 0}</span>
          <div className="pagination-controls">
            <button type="button" disabled={!result?.has_previous || isLoading} onClick={() => setPage((current) => current - 1)}>Previous</button>
            <span>Page {result?.current_page ?? page}</span>
            <button type="button" disabled={!result?.has_next || isLoading} onClick={() => setPage((current) => current + 1)}>Next</button>
          </div>
        </div>
      </section>
      {editingLead && (
        <div className="modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget && !isSaving) setEditingLead(null); }}>
          <form className="edit-modal" onSubmit={saveLead}>
            <div className="modal-heading">
              <div><p className="eyebrow">Lead details</p><h2>Edit lead</h2></div>
              <span className="read-only-id">ID {editingLead.lead_id}</span>
            </div>
            <div className="edit-grid">
              <label>Name<input value={editingLead.name} onChange={(event) => updateField("name", event.target.value)} /></label>
              <label>Company<input value={editingLead.company} onChange={(event) => updateField("company", event.target.value)} /></label>
              <label>Email<input type="email" value={editingLead.email} onChange={(event) => updateField("email", event.target.value)} /></label>
              <label>Phone<input value={editingLead.phone} onChange={(event) => updateField("phone", event.target.value)} /></label>
              <label>Source<select value={editingLead.market_source_id} onChange={(event) => updateField("market_source_id", event.target.value)}><option value="">No source</option>{marketSources.map((option) => <option key={option.id} value={option.id}>{option.name}</option>)}</select></label>
              <label>Priority<select value={editingLead.priority_id} onChange={(event) => updateField("priority_id", event.target.value)}><option value="">No priority</option>{priorities.map((option) => <option key={option.id} value={option.id}>{option.name}</option>)}</select></label>
              <label>Campaign ID<input value={editingLead.campaign_id} onChange={(event) => updateField("campaign_id", event.target.value)} /></label>
              <label>Location<input value={editingLead.location} onChange={(event) => updateField("location", event.target.value)} /></label>
              <label className="edit-message">Message<textarea value={editingLead.message} onChange={(event) => updateField("message", event.target.value)} /></label>
            </div>
            {saveError && <p className="form-error" role="alert">{saveError}</p>}
            <div className="modal-actions"><button className="modal-cancel" type="button" disabled={isSaving} onClick={() => setEditingLead(null)}>Cancel</button><button className="submit-button" type="submit" disabled={isSaving}>{isSaving ? "Saving..." : "Save changes"}</button></div>
          </form>
        </div>
      )}
      {viewingMessage && (
        <div
          className="modal-backdrop"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setViewingMessage(null);
          }}
        >
          <section
            className="edit-modal lead-message-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="lead-message-title"
            aria-describedby="lead-message-content"
          >
            <div className="modal-heading">
              <div>
                <p id="lead-message-title" className="eyebrow">Lead message</p>
              </div>
              <span className="read-only-id">ID {viewingMessage.lead_id}</span>
            </div>
            <p id="lead-message-content" className="lead-message-content">
              {viewingMessage.message || "No message available."}
            </p>
            <div className="modal-actions">
              <button
                ref={messageCloseButtonRef}
                className="modal-cancel"
                type="button"
                aria-label="Close message"
                onClick={() => setViewingMessage(null)}
              >
                Close
              </button>
            </div>
          </section>
        </div>
      )}
      {createValues && (
        <div className="modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget && !isCreating) setCreateValues(null); }}>
          <form className="edit-modal" onSubmit={createLead}>
            <div className="modal-heading">
              <div><p className="eyebrow">Lead details</p><h2>Add lead</h2></div>
            </div>
            <div className="edit-grid">
              <label>Name<input required maxLength={200} value={createValues.name} onChange={(event) => setCreateValues((current) => current ? { ...current, name: event.target.value } : current)} /></label>
              <label>Company<input maxLength={255} value={createValues.company} onChange={(event) => setCreateValues((current) => current ? { ...current, company: event.target.value } : current)} /></label>
              <label>Email<input type="email" maxLength={320} value={createValues.email} onChange={(event) => setCreateValues((current) => current ? { ...current, email: event.target.value } : current)} /></label>
              <label>Phone<input type="tel" maxLength={100} value={createValues.phone} onChange={(event) => setCreateValues((current) => current ? { ...current, phone: event.target.value } : current)} /></label>
              <label>Source<input readOnly value={manualLeadSourceName} /></label>
              <label>Priority<select value={createValues.priority_id} onChange={(event) => setCreateValues((current) => current ? { ...current, priority_id: event.target.value } : current)}><option value="">No priority</option>{priorities.map((option) => <option key={option.id} value={option.id}>{option.name}</option>)}</select></label>
              <label>Location<input maxLength={255} value={createValues.location} onChange={(event) => setCreateValues((current) => current ? { ...current, location: event.target.value } : current)} /></label>
              <label className="edit-message">Message<textarea maxLength={10000} value={createValues.message} onChange={(event) => setCreateValues((current) => current ? { ...current, message: event.target.value } : current)} /></label>
            </div>
            {saveError && <p className="form-error" role="alert">{saveError}</p>}
            <div className="modal-actions"><button className="modal-cancel" type="button" disabled={isCreating} onClick={() => setCreateValues(null)}>Cancel</button><button className="submit-button" type="submit" disabled={isCreating}>{isCreating ? "Saving..." : "Save lead"}</button></div>
          </form>
        </div>
      )}
    </>
  );
}