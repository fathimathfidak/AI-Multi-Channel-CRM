"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";
type Lead = { lead_id: number; name: string | null; company: string | null; email: string | null; phone: string | null; source: string | null; created_at: string };

export default function BusinessManagerSalesPersonLeads() {
  const params = useParams<{ id: string }>();
  const [leads, setLeads] = useState<Lead[]>([]);
  const [error, setError] = useState("");
  useEffect(() => { fetch(`${apiUrl}/staff/business-manager/sales-persons/${params.id}/leads`, { headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` } }).then(async (response) => { if (!response.ok) throw new Error(); const body = await response.json(); setLeads(body.leads); }).catch(() => setError("This Sales Person is not assigned to your team.")); }, [params.id]);
  return <section className="staff-content"><div className="staff-page-heading"><div><span className="staff-kicker">Assigned pipeline</span><h2>Sales Person Leads</h2><p>These leads are visible because this Sales Person belongs to your active team.</p></div></div>{error && <p className="staff-error">{error}</p>}<div className="staff-lead-list">{leads.length === 0 && !error ? <div className="staff-empty">No active leads assigned.</div> : leads.map((lead) => <article className="staff-lead-row" key={lead.lead_id}><div><strong>{lead.name || "Unnamed lead"}</strong><small>{lead.company || "No company"} · {lead.email || "No email"}</small></div><span>{lead.source || "Unknown source"}</span></article>)}</div></section>;
}
