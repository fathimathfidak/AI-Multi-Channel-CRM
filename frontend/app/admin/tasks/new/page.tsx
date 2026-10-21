"use client";

import { FormEvent, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";
type Option = { id: number; name?: string };
type SalesPerson = { user_id: number; first_name: string; last_name?: string | null };
type Form = { assigned_to: number[]; title: string; description: string; task_type: string; priority: string };

function formatApiError(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const messages = detail.map((item) => formatApiError(item)).filter(Boolean);
    if (messages.length) return messages.join("; ");
  }
  if (detail && typeof detail === "object") {
    const message = (detail as { msg?: unknown }).msg;
    if (typeof message === "string") return message;
    const errorMessage = (detail as { message?: unknown }).message;
    if (typeof errorMessage === "string") return errorMessage;
  }
  return "The task could not be created.";
}

export default function NewTask() {
  const router = useRouter();
  const [form, setForm] = useState<Form>({ assigned_to: [], title: "", description: "", task_type: "", priority: "" });
  const [salesPersons, setSalesPersons] = useState<SalesPerson[]>([]);
  const [taskTypes, setTaskTypes] = useState<Option[]>([]);
  const [priorities, setPriorities] = useState<Option[]>([]);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [assignMenuOpen, setAssignMenuOpen] = useState(false);

  useEffect(() => {
    fetch(`${apiUrl}/admin/tasks/options`, { headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` } })
      .then(async (response) => { if (!response.ok) throw new Error(); const body = await response.json(); setSalesPersons(body.sales_persons); setTaskTypes(body.task_types.map((item: { task_type_id: number; name: string }) => ({ id: item.task_type_id, name: item.name }))); setPriorities(body.priorities.map((item: { priority_id: number; name: string }) => ({ id: item.priority_id, name: item.name }))); })
      .catch(() => setError("The task options could not be loaded."));
  }, []);

  function update(field: keyof Form, value: string | number[]) { setForm((current) => ({ ...current, [field]: value })); }

  function toggleSalesPerson(userId: number) {
    setForm((current) => ({
      ...current,
      assigned_to: current.assigned_to.includes(userId)
        ? current.assigned_to.filter((id) => id !== userId)
        : [...current.assigned_to, userId],
    }));
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (form.assigned_to.length === 0) {
      setError("Select at least one Sales Person.");
      return;
    }
    setSaving(true); setError("");
    try {
      const response = await fetch(`${apiUrl}/admin/tasks`, { method: "POST", headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}`, "Content-Type": "application/json" }, body: JSON.stringify({ assigned_to: form.assigned_to, title: form.title, description: form.description || null, task_type: Number(form.task_type), priority: Number(form.priority) }) });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(formatApiError(body.detail));
      router.push("/admin/tasks");
    } catch (requestError) { setError(requestError instanceof Error ? requestError.message : "The task could not be created."); }
    finally { setSaving(false); }
  }

  return <section className="leads-content sales-person-form-page"><div className="leads-header"><div><p className="eyebrow">Admin workspace</p><h1>Create New Task</h1></div></div><form className="edit-modal sales-person-form" onSubmit={submit}><div className="edit-grid"><label>Assign To<div className="multi-select"><div className="selected-users">{form.assigned_to.length === 0 && <span className="multi-select-placeholder">Select Sales Persons</span>}{form.assigned_to.map((userId) => { const person = salesPersons.find((item) => item.user_id === userId); return <span className="selected-user" key={userId}>{person ? `${person.first_name} ${person.last_name || ""}`.trim() : userId}<button type="button" aria-label={`Remove ${person?.first_name || "Sales Person"}`} onClick={() => toggleSalesPerson(userId)}>x</button></span>; })}</div><button className="multi-select-toggle" type="button" aria-expanded={assignMenuOpen} onClick={() => setAssignMenuOpen((open) => !open)}>{assignMenuOpen ? "Close" : "Select"}</button>{assignMenuOpen && <div className="multi-select-menu">{salesPersons.map((person) => <label className="multi-select-option" key={person.user_id}><input type="checkbox" checked={form.assigned_to.includes(person.user_id)} onChange={() => toggleSalesPerson(person.user_id)} /><span>{person.first_name} {person.last_name || ""}</span></label>)}</div>}</div></label><label>Task Title<input type="text" required value={form.title} onChange={(event) => update("title", event.target.value)} /></label><label style={{ gridColumn: "1 / -1" }}>Description<textarea rows={4} value={form.description} onChange={(event) => update("description", event.target.value)} /></label><label>Task Type<select required value={form.task_type} onChange={(event) => update("task_type", event.target.value)}><option value="">Select Task Type</option>{taskTypes.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label><label>Priority<select required value={form.priority} onChange={(event) => update("priority", event.target.value)}><option value="">Select Priority</option>{priorities.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label></div>{error && <p className="form-error" role="alert">{error}</p>}<div className="modal-actions"><Link className="modal-cancel" href="/admin/tasks">Cancel</Link><button className="submit-button" type="submit" disabled={saving}>{saving ? "Creating..." : "Create Task"}</button></div></form></section>;
}