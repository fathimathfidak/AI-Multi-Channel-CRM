"use client";

import { useEffect, useState } from "react";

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

function formatDate(value: string) {
  const timestamp = /(?:Z|[+-]\d{2}:\d{2})$/.test(value) ? value : `${value}Z`;
  return new Intl.DateTimeFormat("en-US", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
    timeZone: "Asia/Kolkata",
  }).format(new Date(timestamp));
}

export default function SalesPersonLeads() {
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

  useEffect(() => {
    const timeout = window.setTimeout(() => setSearch(searchInput.trim()), 300);
    return () => window.clearTimeout(timeout);
  }, [searchInput]);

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
    setData(null);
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
        if (!cancelled) setError("Your leads could not be loaded.");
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

  if (data === null && !error) return <main className="staff-loading">Loading leads...</main>;

  return (
    <section className="staff-content staff-leads-content">
      <div className="staff-page-heading">
        <div>
          <span className="staff-kicker">Personal pipeline</span>
          <h2>My Leads</h2>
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
                  <th>Lead ID</th>
                  <th>Name</th>
                  <th>Company</th>
                  <th>Email</th>
                  <th>Phone</th>
                  <th>Source</th>
                  <th>Message</th>
                  <th>Campaign ID</th>
                  <th>Location</th>
                  <th>Priority</th>
                  <th>Created At</th>
                  <th>Updated At</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {data.leads.map((lead) => (
                  <tr key={lead.lead_id}>
                    <td className="staff-leads-id">{lead.lead_id}</td>
                    <td>{lead.name || "Unnamed lead"}</td>
                    <td>{lead.company || "-"}</td>
                    <td>{lead.email || "-"}</td>
                    <td>{lead.phone || "-"}</td>
                    <td><span className="staff-lead-badge">{lead.source || "Unknown"}</span></td>
                    <td className="staff-leads-message" title={lead.message || undefined}>{lead.message || "-"}</td>
                    <td>{lead.campaign_id || "-"}</td>
                    <td>{lead.location || "-"}</td>
                    <td><span className="staff-lead-badge staff-lead-priority">{lead.priority || "-"}</span></td>
                    <td>{formatDate(lead.created_at)}</td>
                    <td>{formatDate(lead.updated_at)}</td>
                    <td className="staff-leads-actions">-</td>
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
    </section>
  );
}
