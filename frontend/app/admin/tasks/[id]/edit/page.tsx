"use client";

import { FormEvent, useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";
type Option = { id: number; name?: string };
type SalesPerson = { user_id: number; first_name: string; last_name?: string | null };
type Task = { assigned_to: number[]; title: string; description: string | null; task_type: number; priority: number; status: number };

export default function EditTask() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const [task, setTask] = useState<Task | null>(null);
  const [salesPersons, setSalesPersons] = useState<SalesPerson[]>([]);
  const [taskTypes, setTaskTypes] = useState<Option[]>([]);
  const [priorities, setPriorities] = useState<Option[]>([]);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const headers = { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` };
    Promise.all([fetch(`${apiUrl}/admin/tasks/${params.id}`, { headers }), fetch(`${apiUrl}/admin/tasks/options`, { headers })])
      .then(async ([taskResponse, optionsResponse]) => { if (!taskResponse.ok || !optionsResponse.ok) throw new Error(); const taskBody = await taskResponse.json(); const optionsBody = await optionsResponse.json(); setTask(taskBody.task); setSalesPersons(optionsBody.sales_persons); setTaskTypes(optionsBody.task_types.map((item: { task_type_id: number; name: string }) => ({ id: item.task_type_id, name: item.name }))); setPriorities(optionsBody.priorities.map((item: { priority_id: number; name: string }) => ({ id: item.priority_id, name: item.name }))); })
      .catch(() => setError("The task could not be loaded."));
  }, [params.id]);

  function update(field: keyof Task, value: string | number | number[]) { setTask((current) => current ? { ...current, [field]: value } : current); }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!task) return; setSaving(true); setError("");
    try { const response = await fetch(`${apiUrl}/admin/tasks/${params.id}`, { method: "PATCH", headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}`, "Content-Type": "application/json" }, body: JSON.stringify(task) }); const body = await response.json().catch(() => ({})); if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : "The task could not be updated."); router.push("/admin/tasks"); } catch (requestError) { setError(requestError instanceof Error ? requestError.message : "The task could not be updated."); } finally { setSaving(false); }
  }

  if (!task && !error) return <main className="loading-screen">Loading task...</main>;
  return <section className="leads-content sales-person-form-page"><div className="leads-header"><div><p className="eyebrow">Admin workspace</p><h1>Edit Task</h1></div></div>{task && <form className="edit-modal sales-person-form" onSubmit={submit}><div className="edit-grid"><label>Assign To<select required multiple value={task.assigned_to.map(String)} onChange={(event) => update("assigned_to", Array.from(event.target.selectedOptions, (option) => Number(option.value)))}>{salesPersons.map((person) => <option key={person.user_id} value={person.user_id}>{person.first_name} {person.last_name || ""}</option>)}</select></label><label>Task Title<input required value={task.title} onChange={(event) => update("title", event.target.value)} /></label><label style={{ gridColumn: "1 / -1" }}>Description<textarea rows={4} value={task.description || ""} onChange={(event) => update("description", event.target.value)} /></label><label>Task Type<select required value={task.task_type} onChange={(event) => update("task_type", Number(event.target.value))}>{taskTypes.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label><label>Priority<select required value={task.priority} onChange={(event) => update("priority", Number(event.target.value))}>{priorities.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label><label>Status<select value={task.status} onChange={(event) => update("status", Number(event.target.value))}><option value={0}>Pending</option><option value={1}>Completed</option></select></label></div>{error && <p className="form-error" role="alert">{error}</p>}<div className="modal-actions"><Link className="modal-cancel" href="/admin/tasks">Cancel</Link><button className="submit-button" type="submit" disabled={saving}>{saving ? "Saving..." : "Save changes"}</button></div></form>}{error && !task && <p className="form-error" role="alert">{error}</p>}</section>;
}