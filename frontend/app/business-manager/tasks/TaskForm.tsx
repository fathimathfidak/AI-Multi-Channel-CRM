"use client";

import { FormEvent, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";
type SalesPerson = { user_id: number; first_name: string; last_name?: string | null };
type Option = { id: number; name: string };
type Task = { assigned_to: number[]; title: string; description: string | null; task_type: number; priority: number; status: number };
type Form = { assigned_to: number[]; title: string; description: string; task_type: string; priority: string; status: string };

type Props = {
  mode: "create" | "edit";
  taskId?: string;
  initialTask?: Task;
};

function formatApiError(detail: unknown, fallback: string): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((item) => formatApiError(item, "")).filter(Boolean).join("; ") || fallback;
  if (detail && typeof detail === "object") {
    const message = (detail as { msg?: unknown }).msg;
    if (typeof message === "string") return message;
  }
  return fallback;
}

export default function TaskForm({ mode, taskId, initialTask }: Props) {
  const router = useRouter();
  const [salesPersons, setSalesPersons] = useState<SalesPerson[]>([]);
  const [taskTypes, setTaskTypes] = useState<Option[]>([]);
  const [priorities, setPriorities] = useState<Option[]>([]);
  const [form, setForm] = useState<Form>({
    assigned_to: initialTask?.assigned_to || [],
    title: initialTask?.title || "",
    description: initialTask?.description || "",
    task_type: initialTask?.task_type?.toString() || "",
    priority: initialTask?.priority?.toString() || "",
    status: initialTask?.status?.toString() || "0",
  });
  const [menuOpen, setMenuOpen] = useState(false);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const token = sessionStorage.getItem("access_token");
    fetch(`${apiUrl}/business-manager/tasks/options`, { headers: { Authorization: `Bearer ${token}` } })
      .then(async (response) => {
        const body = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(formatApiError(body.detail, "Task options could not be loaded."));
        setSalesPersons(body.sales_persons);
        setTaskTypes(body.task_types.map((item: { task_type_id: number; name: string }) => ({ id: item.task_type_id, name: item.name })));
        setPriorities(body.priorities.map((item: { priority_id: number; name: string }) => ({ id: item.priority_id, name: item.name })));
      })
      .catch((requestError) => setError(requestError instanceof Error ? requestError.message : "Task options could not be loaded."));
  }, []);

  function update(field: keyof Form, value: string | number[]) {
    setForm((current) => ({ ...current, [field]: value }));
  }

  function toggleAssignee(userId: number) {
    update("assigned_to", form.assigned_to.includes(userId)
      ? form.assigned_to.filter((id) => id !== userId)
      : [...form.assigned_to, userId]);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (form.assigned_to.length === 0) { setError("Select at least one Sales Person."); return; }
    setSaving(true); setError("");
    const payload = {
      assigned_to: form.assigned_to,
      title: form.title,
      description: form.description || null,
      task_type: Number(form.task_type),
      priority: Number(form.priority),
      ...(mode === "edit" ? { status: Number(form.status) } : {}),
    };
    try {
      const response = await fetch(`${apiUrl}/business-manager/tasks${taskId ? `/${taskId}` : ""}`, {
        method: mode === "create" ? "POST" : "PATCH",
        headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}`, "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(formatApiError(body.detail, "The task could not be saved."));
      router.push("/business-manager/tasks");
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "The task could not be saved.");
    } finally { setSaving(false); }
  }

  return <form className="staff-task-form" onSubmit={submit}>
    <div className="staff-task-grid">
      <label>Assign To
        <div className="staff-multi-select">
          <div className="staff-selected-users">
            {form.assigned_to.length === 0 && <span className="staff-select-placeholder">Select Sales Persons</span>}
            {form.assigned_to.map((userId) => {
              const person = salesPersons.find((item) => item.user_id === userId);
              return <span className="staff-selected-user" key={userId}>{person ? `${person.first_name} ${person.last_name || ""}`.trim() : userId}<button type="button" aria-label={`Remove ${person?.first_name || "Sales Person"}`} onClick={() => toggleAssignee(userId)}>x</button></span>;
            })}
          </div>
          <button className="staff-select-toggle" type="button" aria-expanded={menuOpen} onClick={() => setMenuOpen((open) => !open)}>{menuOpen ? "Close" : "Select"}</button>
          {menuOpen && <div className="staff-select-menu">{salesPersons.map((person) => <label className="staff-select-option" key={person.user_id}><input type="checkbox" checked={form.assigned_to.includes(person.user_id)} onChange={() => toggleAssignee(person.user_id)} /><span>{person.first_name} {person.last_name || ""}</span></label>)}</div>}
        </div>
      </label>
      <label>Task Title<input type="text" required value={form.title} onChange={(event) => update("title", event.target.value)} /></label>
      <label className="staff-task-wide">Description<textarea rows={5} value={form.description} onChange={(event) => update("description", event.target.value)} /></label>
      <label>Task Type<select required value={form.task_type} onChange={(event) => update("task_type", event.target.value)}><option value="">Select Task Type</option>{taskTypes.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
      <label>Priority<select required value={form.priority} onChange={(event) => update("priority", event.target.value)}><option value="">Select Priority</option>{priorities.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
      {mode === "edit" && <label>Status<select value={form.status} onChange={(event) => update("status", event.target.value)}><option value="0">Pending</option><option value="1">Completed</option></select></label>}
    </div>
    {error && <p className="staff-error" role="alert">{error}</p>}
    <div className="staff-task-actions"><Link className="staff-secondary-button" href="/business-manager/tasks">Cancel</Link><button className="staff-primary-button" type="submit" disabled={saving}>{saving ? "Saving..." : mode === "create" ? "Create Task" : "Save changes"}</button></div>
  </form>;
}
