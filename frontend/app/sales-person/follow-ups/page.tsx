"use client";

import { useEffect, useState } from "react";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";
type FollowUp = { follow_id: number; f_datetime: string; f_notes: string | null; type_name: string; status_name: string; purpose_name: string; lead_name: string | null; company: string | null };

export default function SalesPersonFollowUps() {
  const [followUps, setFollowUps] = useState<FollowUp[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    fetch(`${apiUrl}/sales-person/follow-ups`, { headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` } })
      .then(async (response) => { const body = await response.json().catch(() => ({})); if (!response.ok) throw new Error(body.detail || "Follow-Ups could not be loaded."); setFollowUps(body.follow_ups); })
      .catch((requestError) => setError(requestError instanceof Error ? requestError.message : "Follow-Ups could not be loaded."));
  }, []);
  if (followUps === null && !error) return <main className="staff-loading">Loading Follow-Ups...</main>;
  return <section className="staff-content staff-task-page"><div className="staff-page-heading"><span className="staff-kicker">Sales activity</span><h2>Follow-Ups</h2><p>Follow-Ups assigned to your leads.</p></div>{error && <p className="staff-error">{error}</p>}<div className="staff-task-list"><div className="staff-task-list-header"><span>Lead</span><span>Date</span><span>Type</span><span>Status</span><span>Purpose</span><span>Notes</span></div>{followUps?.length === 0 ? <div className="staff-empty">No Follow-Ups assigned yet.</div> : followUps?.map((followUp) => <div className="staff-task-row" key={followUp.follow_id}><strong>{followUp.company || followUp.lead_name || `Lead ${followUp.follow_id}`}</strong><span>{new Date(`${followUp.f_datetime}Z`).toLocaleString()}</span><span>{followUp.type_name}</span><span>{followUp.status_name}</span><span>{followUp.purpose_name}</span><span>{followUp.f_notes || "-"}</span></div>)}</div></section>;
}
