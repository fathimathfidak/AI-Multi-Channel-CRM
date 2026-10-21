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
  const [error, setError] = useState("");

  useEffect(() => {
    setData(null);
    setError("");
    fetch(`${apiUrl}/staff/sales-person/leads?page=${page}&page_size=${pageSize}`, {
      headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` },
    })
      .then(async (response) => {
        if (!response.ok) throw new Error();
        setData((await response.json()) as LeadsResponse);
      })
      .catch(() => setError("Your leads could not be loaded."));
  }, [page]);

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
      {error && <p className="staff-error">{error}</p>}
      {data?.leads.length === 0 ? (
        <div className="staff-empty staff-leads-empty">No active leads assigned.</div>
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
