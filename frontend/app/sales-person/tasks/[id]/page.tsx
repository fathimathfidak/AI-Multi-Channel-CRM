"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";
type Task = { task_id: number; title: string; description: string | null; task_type_name: string; priority_name: string; status: number; created_at: string };

function formatDate(value: string) {
  const timestamp = /(?:Z|[+-]\d{2}:\d{2})$/.test(value) ? value : `${value}Z`;
  return new Intl.DateTimeFormat("en-US", { day: "2-digit", month: "short", year: "numeric", hour: "numeric", minute: "2-digit", hour12: true, timeZone: "Asia/Kolkata" }).format(new Date(timestamp));
}

export default function SalesPersonTaskDetail() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const [task, setTask] = useState<Task | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    fetch(`${apiUrl}/sales-person/tasks/${params.id}`, { headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` } })
      .then(async (response) => { if (!response.ok) throw new Error(); setTask((await response.json()).task); })
      .catch(() => setError("This task is not assigned to you or could not be loaded."));
  }, [params.id]);
  async function updateStatus(status: number) {
    setSaving(true); setError("");
    try {
      const response = await fetch(`${apiUrl}/sales-person/tasks/${params.id}`, { method: "PATCH", headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}`, "Content-Type": "application/json" }, body: JSON.stringify({ status }) });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.detail || "The task could not be updated.");
      setTask(body.task);
    } catch (requestError) { setError(requestError instanceof Error ? requestError.message : "The task could not be updated."); }
    finally { setSaving(false); }
  }
  if (!task && !error) return <main className="staff-loading">Loading task...</main>;
  return <section className="staff-content"><div className="staff-page-heading"><div><span className="staff-kicker">Personal workspace</span><h2>Task Details</h2><p>Review the task assigned to your Sales Person account.</p></div></div>{error && <p className="staff-error">{error}</p>}{task && <article className="staff-task-detail"><div><span className="staff-kicker">Task</span><h3>{task.title}</h3></div><p className="staff-task-description">{task.description || "No description provided."}</p><dl className="staff-task-detail-grid"><div><dt>Task Type</dt><dd>{task.task_type_name}</dd></div><div><dt>Priority</dt><dd>{task.priority_name}</dd></div><div><dt>Status</dt><dd>{task.status === 1 ? "Completed" : "Pending"}</dd></div><div><dt>Created At</dt><dd>{formatDate(task.created_at)}</dd></div></dl><div className="staff-task-actions"><Link className="staff-secondary-button" href="/sales-person/tasks">Back to Tasks</Link>{task.status === 0 && <button className="staff-primary-button" type="button" disabled={saving} onClick={() => updateStatus(1)}>{saving ? "Saving..." : "Mark as Completed"}</button>}{task.status === 1 && <button className="staff-secondary-button" type="button" disabled={saving} onClick={() => updateStatus(0)}>Reopen Task</button>}</div></article>}</section>;
}
