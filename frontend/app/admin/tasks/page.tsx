"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";

type Task = {
  task_id: number;
  assigned_to_name: string;
  title: string;
  task_type_name: string;
  priority_name: string;
  status: number;
  created_at: string;
};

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

export default function AdminTasks() {
  const [tasks, setTasks] = useState<Task[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    fetch(`${apiUrl}/admin/tasks`, {
      headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` },
    })
      .then(async (response) => {
        if (!response.ok) throw new Error();
        setTasks((await response.json()).tasks);
      })
      .catch(() => setError("The tasks could not be loaded. Please try again."));
  }, []);

  if (tasks === null && !error) return <main className="loading-screen">Loading tasks...</main>;

  return (
    <section className="leads-content">
      <div className="leads-header">
        <div><p className="eyebrow">Admin workspace</p><h1>Tasks</h1></div>
        <Link className="submit-button add-customer-button" href="/admin/tasks/new">+ Create Task</Link>
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}
      <div className="leads-table-wrap">
        <table className="leads-table">
          <thead><tr><th>TASK</th><th>ASSIGNED TO</th><th>TASK TYPE</th><th>PRIORITY</th><th>STATUS</th><th>CREATED AT</th><th>ACTIONS</th></tr></thead>
          <tbody>
            {tasks?.length === 0 ? <tr><td colSpan={7}>No tasks available</td></tr> : tasks?.map((task) => (
              <tr key={task.task_id}>
                <td>{task.title}</td>
                <td>{task.assigned_to_name}</td>
                <td>{task.task_type_name}</td>
                <td>{task.priority_name}</td>
                <td><span className={`customer-status customer-status-${task.status}`}>{task.status === 1 ? "Completed" : "Pending"}</span></td>
                <td>{formatDate(task.created_at)}</td>
                <td><Link className="table-action" href={`/admin/tasks/${task.task_id}/edit`}>Edit</Link></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}