"use client";

import { useEffect, useState } from "react";
import Link from "next/link";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";
type Task = { task_id: number; title: string; assigned_to_name: string; task_type_name: string; priority_name: string; status: number; created_at: string };

function formatDate(value: string) {
  const timestamp = /(?:Z|[+-]\d{2}:\d{2})$/.test(value) ? value : `${value}Z`;
  const parts = new Intl.DateTimeFormat("en-US", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
    timeZone: "Asia/Kolkata",
  }).formatToParts(new Date(timestamp));
  const get = (type: string) => parts.find((part) => part.type === type)?.value || "";
  return `${get("day")} ${get("month")} ${get("year")}, ${get("hour")}:${get("minute")} ${get("dayPeriod")}`;
}

export default function BusinessManagerTasks() {
  const [tasks, setTasks] = useState<Task[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    fetch(`${apiUrl}/business-manager/tasks`, { headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` } })
      .then(async (response) => { if (!response.ok) throw new Error(); setTasks((await response.json()).tasks); })
      .catch(() => setError("Your tasks could not be loaded."));
  }, []);
  if (tasks === null && !error) return <main className="staff-loading">Loading tasks...</main>;
  return <section className="staff-content staff-task-page"><div className="staff-page-heading"><span className="staff-kicker">Team operations</span><div className="staff-task-heading-row"><h2>Tasks</h2><Link className="staff-primary-button" href="/business-manager/tasks/new">+ Create Task</Link></div><p>Tasks created for your assigned Sales Persons.</p></div>{error && <p className="staff-error">{error}</p>}<div className="staff-task-list"><div className="staff-task-list-header"><span>Task</span><span>Assigned To</span><span>Type</span><span>Priority</span><span>Status</span><span>Created At</span><span>Actions</span></div>{tasks?.length === 0 ? <div className="staff-empty">No tasks created yet.</div> : tasks?.map((task) => <div className="staff-task-row" key={task.task_id}><strong>{task.title}</strong><span>{task.assigned_to_name}</span><span>{task.task_type_name}</span><span>{task.priority_name}</span><span className="staff-task-status">{task.status === 1 ? "Completed" : "Pending"}</span><span>{formatDate(task.created_at)}</span><Link className="staff-secondary-button staff-task-edit" href={`/business-manager/tasks/${task.task_id}/edit`}>Edit</Link></div>)}</div></section>;
}
