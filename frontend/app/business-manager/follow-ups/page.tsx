"use client";

import { FormEvent, useEffect, useRef, useState } from "react";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";
type Lead = { lead_id: number; company: string | null; name: string | null; email: string | null; phone: string | null; sales_person_name: string };
type Option = { id: number; name: string };
type Form = { f_datetime: string; f_type: string; f_status: string; f_notes: string; f_next_datetime: string; f_purpose: string };
type FollowUp = { follow_id: number; lead_id: number; lead_name: string | null; sales_person_name: string; f_datetime: string; follow_up_type_name: string; status_name: string; purpose_name: string; notes: string | null; next_datetime: string | null; created_by: number; created_at: string | null };

function formatApiError(detail: unknown, fallback: string): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((item) => formatApiError(item, "")).filter(Boolean).join("; ") || fallback;
  if (detail && typeof detail === "object" && typeof (detail as { msg?: unknown }).msg === "string") return (detail as { msg: string }).msg;
  return fallback;
}

export default function BusinessManagerFollowUps() {
  const selectorRef = useRef<HTMLDivElement>(null);
  const [leads, setLeads] = useState<Lead[]>([]);
  const [types, setTypes] = useState<Option[]>([]);
  const [statuses, setStatuses] = useState<Option[]>([]);
  const [purposes, setPurposes] = useState<Option[]>([]);
  const [selected, setSelected] = useState<number[]>([]);
  const [search, setSearch] = useState("");
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const [form, setForm] = useState<Form>({ f_datetime: "", f_type: "", f_status: "", f_notes: "", f_next_datetime: "", f_purpose: "" });
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [followUps, setFollowUps] = useState<FollowUp[]>([]);
  const [loadingFollowUps, setLoadingFollowUps] = useState(true);

  async function loadFollowUps() {
    setLoadingFollowUps(true);
    try {
      const response = await fetch(`${apiUrl}/business-manager/follow-ups`, { headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` } });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(formatApiError(body.detail, "Follow-Ups could not be loaded."));
      setFollowUps(body.follow_ups);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Follow-Ups could not be loaded.");
    } finally {
      setLoadingFollowUps(false);
    }
  }

  useEffect(() => {
    fetch(`${apiUrl}/business-manager/follow-ups/options`, { headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` } })
      .then(async (response) => { const body = await response.json().catch(() => ({})); if (!response.ok) throw new Error(formatApiError(body.detail, "Follow-Up options could not be loaded.")); setLeads(body.leads); setTypes(body.types.map((item: { follow_up_type_id: number; name: string }) => ({ id: item.follow_up_type_id, name: item.name }))); setStatuses(body.statuses.map((item: { follow_up_status_id: number; name: string }) => ({ id: item.follow_up_status_id, name: item.name }))); setPurposes(body.purposes.map((item: { follow_up_purpose_id: number; name: string }) => ({ id: item.follow_up_purpose_id, name: item.name }))); })
      .catch((requestError) => setError(requestError instanceof Error ? requestError.message : "Follow-Up options could not be loaded."));
  }, []);

  useEffect(() => { void loadFollowUps(); }, []);

  useEffect(() => {
    function closeOnOutsideClick(event: MouseEvent) {
      if (selectorRef.current && !selectorRef.current.contains(event.target as Node)) setDropdownOpen(false);
    }
    document.addEventListener("mousedown", closeOnOutsideClick);
    return () => document.removeEventListener("mousedown", closeOnOutsideClick);
  }, []);

  function toggleLead(leadId: number) {
    setSelected((current) => current.includes(leadId) ? current.filter((id) => id !== leadId) : [...current, leadId]);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (selected.length === 0) { setError("Select at least one lead."); return; }
    setSaving(true); setError("");
    try {
      const response = await fetch(`${apiUrl}/business-manager/follow-ups`, { method: "POST", headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}`, "Content-Type": "application/json" }, body: JSON.stringify({ lead_ids: selected, ...form, f_next_datetime: form.f_next_datetime || null }) });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(formatApiError(body.detail, "The Follow-Up could not be created."));
      setSelected([]);
      setForm({ f_datetime: "", f_type: "", f_status: "", f_notes: "", f_next_datetime: "", f_purpose: "" });
      await loadFollowUps();
    } catch (requestError) { setError(requestError instanceof Error ? requestError.message : "The Follow-Up could not be created."); }
    finally { setSaving(false); }
  }

  const visibleLeads = leads.filter((lead) => `${lead.company || ""} ${lead.name || ""} ${lead.email || ""} ${lead.sales_person_name}`.toLowerCase().includes(search.toLowerCase()));
  return <section className="staff-content staff-task-page"><div className="staff-page-heading"><span className="staff-kicker">Team operations</span><h2>Follow-Ups</h2><p>Create one common Follow-Up for multiple assigned leads.</p></div><form className="staff-task-form" onSubmit={submit}><h3 className="staff-form-section-heading">Create Follow-Up</h3><div className="staff-task-grid"><div className="staff-task-wide staff-follow-up-selector" ref={selectorRef}><label htmlFor="follow-up-leads">Search and select leads</label><button id="follow-up-leads" className="staff-follow-up-select" type="button" aria-expanded={dropdownOpen} onClick={() => setDropdownOpen((open) => !open)}>{selected.length === 0 ? "Select leads..." : `${selected.length} lead${selected.length === 1 ? "" : "s"} selected`}<span aria-hidden="true">▼</span></button>{dropdownOpen && <div className="staff-select-menu staff-follow-up-dropdown"><input type="search" placeholder="Search authorized leads" value={search} onChange={(event) => setSearch(event.target.value)} autoFocus />{visibleLeads.length === 0 ? <span className="staff-select-placeholder">No eligible leads found</span> : visibleLeads.map((lead) => <label className="staff-select-option" key={lead.lead_id}><input type="checkbox" checked={selected.includes(lead.lead_id)} onChange={() => toggleLead(lead.lead_id)} /><span>{lead.company || lead.name || `Lead ${lead.lead_id}`} <small> - {lead.sales_person_name}</small></span></label>)}</div>}<strong className="staff-follow-up-count">{selected.length} lead{selected.length === 1 ? "" : "s"} selected</strong></div><label>Follow-Up Date and Time<input required type="datetime-local" value={form.f_datetime} onChange={(event) => setForm({ ...form, f_datetime: event.target.value })} /></label><label>Type<select required value={form.f_type} onChange={(event) => setForm({ ...form, f_type: event.target.value })}><option value="">Select Type</option>{types.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label><label>Status<select required value={form.f_status} onChange={(event) => setForm({ ...form, f_status: event.target.value })}><option value="">Select Status</option>{statuses.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label><label>Purpose<select required value={form.f_purpose} onChange={(event) => setForm({ ...form, f_purpose: event.target.value })}><option value="">Select Purpose</option>{purposes.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label><label>Next Date and Time<input type="datetime-local" value={form.f_next_datetime} onChange={(event) => setForm({ ...form, f_next_datetime: event.target.value })} /></label><label className="staff-task-wide">Notes<textarea rows={5} value={form.f_notes} onChange={(event) => setForm({ ...form, f_notes: event.target.value })} /></label></div>{error && <p className="staff-error" role="alert">{error}</p>}<div className="staff-task-actions"><button className="staff-primary-button" type="submit" disabled={saving}>{saving ? "Creating..." : "Create Follow-Up"}</button></div></form><section className="staff-follow-up-list"><div className="staff-form-section-heading"><h3>Follow-Ups List</h3></div>{loadingFollowUps ? <p className="staff-empty">Loading Follow-Ups...</p> : followUps.length === 0 ? <p className="staff-empty">No Follow-Ups exist yet.</p> : <div className="staff-follow-up-table-wrap"><table className="staff-follow-up-table"><thead><tr><th>Lead</th><th>Sales Person</th><th>Date</th><th>Type</th><th>Status</th><th>Purpose</th><th>Notes</th><th>Next Date</th></tr></thead><tbody>{followUps.map((followUp) => <tr key={followUp.follow_id}><td>{followUp.lead_name || `Lead ${followUp.lead_id}`}</td><td>{followUp.sales_person_name || "-"}</td><td>{new Date(followUp.f_datetime).toLocaleString()}</td><td>{followUp.follow_up_type_name}</td><td>{followUp.status_name}</td><td>{followUp.purpose_name}</td><td>{followUp.notes || "-"}</td><td>{followUp.next_datetime ? new Date(followUp.next_datetime).toLocaleString() : "-"}</td></tr>)}</tbody></table></div>}</section></section>;
}
