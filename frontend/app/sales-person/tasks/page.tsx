"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { formatISTTaskDateTime } from "../../../lib/dateTime";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";
type Task = { task_id: number; title: string; description: string | null; task_type_name: string; priority_name: string; status: number; created_at: string };

function formatDate(value: string) {
  return formatISTTaskDateTime(value);
}

export default function SalesPersonTasks() {
  const [tasks, setTasks] = useState<Task[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    fetch(`${apiUrl}/sales-person/tasks`, { headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` } })
      .then(async (response) => { if (!response.ok) throw new Error(); setTasks((await response.json()).tasks); })
      .catch(() => setError("Your assigned tasks could not be loaded."));
  }, []);
  if (tasks === null && !error) return <main className="staff-loading">Loading tasks...</main>;
  return <section className="staff-content"><div className="staff-page-heading"><div><span className="staff-kicker">Personal workspace</span><h2>My Tasks</h2><p>Tasks assigned to your Sales Person account.</p></div></div>{error && <p className="staff-error">{error}</p>}<div className="staff-task-list"><div className="staff-task-list-header"><span>Task</span><span>Description</span><span>Type</span><span>Priority</span><span>Status</span><span>Created At</span></div>{tasks?.length === 0 ? <div className="staff-empty">No tasks assigned.</div> : tasks?.map((task) => <Link className="staff-task-row staff-task-link-row" href={`/sales-person/tasks/${task.task_id}`} key={task.task_id}><strong>{task.title}</strong><span>{task.description || "-"}</span><span>{task.task_type_name}</span><span>{task.priority_name}</span><span className="staff-task-status">{task.status === 1 ? "Completed" : "Pending"}</span><span>{formatDate(task.created_at)}</span></Link>)}</div></section>;
}
