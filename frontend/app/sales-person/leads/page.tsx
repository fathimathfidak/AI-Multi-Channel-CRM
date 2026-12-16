"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  formatISTTaskDateTime,
  formatLegacyTaskDateTime,
  isStandardizedTimestamp,
  TimestampMetadata,
} from "../../../lib/dateTime";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";
const pageSize = 50;

type Lead = {
  lead_id: number;
  name: string | null;
  company: string | null;
  email: string | null;
  phone: string | null;
  source: string | null;
  message: string | null;
  campaign_id: string | null;
  location: string | null;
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

function formatLeadDate(value: string, metadata?: TimestampMetadata) {
  return isStandardizedTimestamp(metadata, "created_at")
    ? formatISTTaskDateTime(value)
    : formatLegacyTaskDateTime(value);
}

function buildSalesPersonLeadsQuery(
  page: number,
  search: string,
  marketSourceId: string,
  priorityId: string,
  fromDate: string,
  toDate: string,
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
  return params.toString();
}

export default function SalesPersonLeads() {
  const router = useRouter();
  const [data, setData] = useState<LeadsResponse | null>(null);
  const [page, setPage] = useState(1);
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [marketSourceId, setMarketSourceId] = useState("");
  const [priorityId, setPriorityId] = useState("");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const [marketSources, setMarketSources] = useState<LookupOption[]>([]);
  const [priorities, setPriorities] = useState<LookupOption[]>([]);
  const [optionsError, setOptionsError] = useState("");
  const [error, setError] = useState("");
  const [isLoading, setIsLoading] = useState(true);
  const [viewingMessage, setViewingMessage] = useState<
    Pick<Lead, "lead_id" | "name" | "message"> | null
  >(null);
  const messageTriggerRef = useRef<HTMLButtonElement | null>(null);
  const messageCloseButtonRef = useRef<HTMLButtonElement | null>(null);
  const closeViewingMessage = useCallback(() => {
    setViewingMessage(null);
    window.requestAnimationFrame(() => messageTriggerRef.current?.focus());
  }, []);

  useEffect(() => {
    const timeout = window.setTimeout(() => setSearch(searchInput.trim()), 300);
    return () => window.clearTimeout(timeout);
  }, [searchInput]);

  useEffect(() => {
    if (!viewingMessage) return;

    messageCloseButtonRef.current?.focus();
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") closeViewingMessage();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [closeViewingMessage, viewingMessage]);

  useEffect(() => {
    let cancelled = false;
    fetch(`${apiUrl}/staff/sales-person/lead-options`, {
      headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` },
    })
      .then(async (response) => {
        if (!response.ok) throw new Error();
        return response.json();
      })
      .then((options) => {
        if (cancelled) return;
        setMarketSources(options.market_sources.map(
          (item: { market_source_id: number; name: string }) => ({
            id: item.market_source_id,
            name: item.name,
          }),
        ));
        setPriorities(options.priorities.map(
          (item: { priority_id: number; name: string }) => ({
            id: item.priority_id,
            name: item.name,
          }),
        ));
        setOptionsError("");
      })
      .catch(() => {
        if (!cancelled) setOptionsError("Lead filter options could not be loaded.");
      });

    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    setIsLoading(true);
    setError("");
    const query = buildSalesPersonLeadsQuery(
      page,
      search,
      marketSourceId,
      priorityId,
      fromDate,
      toDate,
    );
    fetch(`${apiUrl}/staff/sales-person/leads?${query}`, {
      headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` },
    })
      .then(async (response) => {
        if (!response.ok) throw new Error();
        const result = (await response.json()) as LeadsResponse;
        if (!cancelled) setData(result);
      })
      .catch(() => {
        if (!cancelled) {
          setData(null);
          setError("Your leads could not be loaded.");
        }
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [fromDate, marketSourceId, page, priorityId, search, toDate]);

  function clearFilters() {
    setSearchInput("");
    setSearch("");
    setMarketSourceId("");
    setPriorityId("");
    setFromDate("");
    setToDate("");
    setPage(1);
  }

  const hasActiveFilters = Boolean(
    searchInput.trim() || marketSourceId || priorityId || fromDate || toDate,
  );
  const countIsUpdating = isLoading || searchInput.trim() !== search;

  if (data === null && !error) return <main className="staff-loading">Loading leads...</main>;

  return (
    <section className="staff-content staff-leads-content">
      <div className="staff-page-heading">
        <div>
          <span className="staff-kicker">Personal pipeline</span>
          <h2>My Leads</h2>
          <p aria-live="polite">
            {countIsUpdating
              ? "Updating count…"
              : error
                ? "Count unavailable"
                : data
                  ? `${data.total_count} matching ${data.total_count === 1 ? "lead" : "leads"}`
                  : "Count unavailable"}
          </p>
          <p>Only leads actively assigned to your Sales Person account are shown.</p>
        </div>
      </div>
      <div className="staff-lead-filter-panel" aria-label="Filter leads">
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
        <button
          className="lead-filter-reset"
          type="button"
          onClick={clearFilters}
          disabled={!hasActiveFilters}
        >
          Clear filters
        </button>
      </div>
      {optionsError && <p className="staff-error" role="alert">{optionsError}</p>}
      {error && <p className="staff-error">{error}</p>}
      {data?.leads.length === 0 ? (
        <div className="staff-empty staff-leads-empty">
          {hasActiveFilters ? "No leads match your filters." : "No active leads assigned."}
        </div>
      ) : data ? (
        <>
          <div className="staff-leads-table-wrap">
            <table className="staff-leads-table">
              <thead>
                <tr>
                  <th scope="col">ID</th>
                  <th scope="col">Name</th>
                  <th scope="col">Contacts</th>
                  <th scope="col">Source</th>
                  <th scope="col">Priority</th>
                  <th scope="col">Messages</th>
                  <th scope="col">Actions</th>
                </tr>
              </thead>
              <tbody>
                {data.leads.map((lead) => (
                  <tr
                    key={lead.lead_id}
                    onClick={() => router.push(`/sales-person/leads/${lead.lead_id}?tab=summary`)}
                    style={{ cursor: "pointer" }}
                  >
                    <td className="staff-leads-id">{lead.lead_id}</td>
                    <td className="staff-leads-name-cell">
                      <span className="staff-leads-name" title={lead.name || "Unnamed lead"}>
                        {lead.name || "Unnamed lead"}
                      </span>
                      {lead.company && (
                        <span className="staff-leads-name-detail" title={lead.company}>
                          {lead.company}
                        </span>
                      )}
                      {lead.location && (
                        <span className="staff-leads-name-detail" title={lead.location}>
                          {lead.location}
                        </span>
                      )}
                    </td>
                    <td className="staff-leads-contacts">
                      {lead.phone && (
                        <span className="staff-leads-contact-phone" title={lead.phone}>
                          {lead.phone}
                        </span>
                      )}
                      {lead.email && (
                        <span
                          className="staff-leads-contact-email staff-leads-name-detail"
                          title={lead.email}
                        >
                          {lead.email}
                        </span>
                      )}
                      {!lead.phone && !lead.email && "-"}
                    </td>
                    <td className="staff-leads-source">
                      <span className="staff-lead-badge">{lead.source || "Unknown"}</span>
                      <time className="staff-leads-name-detail" dateTime={lead.created_at}>
                        {formatLeadDate(lead.created_at, lead.timestamp_metadata)}
                      </time>
                    </td>
                    <td className="staff-leads-priority">
                      <span className="staff-lead-badge staff-lead-priority">
                        {lead.priority || "-"}
                      </span>
                    </td>
                    <td className="staff-leads-message">
                      {lead.message ? (
                        <button
                          className="staff-lead-message-link"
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
                      ) : (
                        <span className="staff-lead-no-message">No message available</span>
                      )}
                    </td>
                    <td className="staff-leads-actions">
                      <button
                        className="table-action lead-icon-action"
                        type="button"
                        aria-label={`Edit ${lead.name || "lead"}`}
                        title={`Edit ${lead.name || "lead"}`}
                        onClick={(event) => {
                          event.stopPropagation();
                          router.push(`/sales-person/leads/${lead.lead_id}?tab=settings`);
                        }}
                      >
                        <svg aria-hidden="true" viewBox="0 0 24 24"><path d="m15 5 4 4M4 20h4L19 9a2.1 2.1 0 0 0-4-4L4 16v4Z" /></svg>
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="staff-leads-pagination" aria-label="Leads pagination">
            <span>Showing page {data.current_page} of {data.total_pages || 1} ({data.total_count} leads)</span>
            <div>
              <button type="button" disabled={!data.has_previous} onClick={() => setPage((current) => current - 1)}>Previous</button>
              <button type="button" disabled={!data.has_next} onClick={() => setPage((current) => current + 1)}>Next</button>
            </div>
          </div>
        </>
      ) : null}
      {viewingMessage && (
        <div
          className="modal-backdrop"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) closeViewingMessage();
          }}
        >
          <section
            className="edit-modal lead-message-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="staff-lead-message-title"
            aria-describedby="staff-lead-message-content"
          >
            <div className="modal-heading">
              <div>
                <p id="staff-lead-message-title" className="eyebrow">Lead message</p>
              </div>
              <span className="read-only-id">ID {viewingMessage.lead_id}</span>
            </div>
            <p id="staff-lead-message-content" className="lead-message-content">
              {viewingMessage.message || "No message available"}
            </p>
            <div className="modal-actions">
              <button
                ref={messageCloseButtonRef}
                className="modal-cancel"
                type="button"
                aria-label="Close message"
                onClick={closeViewingMessage}
              >
                Close
              </button>
            </div>
          </section>
        </div>
      )}
    </section>
  );
}
