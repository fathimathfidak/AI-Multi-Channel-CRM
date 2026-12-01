"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { formatISTTaskDateTime } from "../../../lib/dateTime";
import styles from "./tasks.module.css";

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
  return formatISTTaskDateTime(value);
}

export default function AdminTasks() {
  const [tasks, setTasks] = useState<Task[] | null>(null);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [deletingTaskId, setDeletingTaskId] = useState<number | null>(null);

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

  async function deleteTask(task: Task) {
    if (!window.confirm(`Delete "${task.title}" and its assignment notifications?`)) return;
    setError("");
    setSuccess("");
    setDeletingTaskId(task.task_id);
    let response: Response;
    try {
      response = await fetch(`${apiUrl}/admin/tasks/${task.task_id}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` },
      });
    } catch {
      setError("The task could not be deleted. Check your connection and try again.");
      setDeletingTaskId(null);
      return;
    }
    if (!response.ok) {
      setError(response.status === 403
        ? "You do not have permission to delete this task."
        : response.status === 404
          ? "This task no longer exists."
          : "The task could not be deleted. Please try again.");
      setDeletingTaskId(null);
      return;
    }
    setTasks((current) => current?.filter((item) => item.task_id !== task.task_id) ?? current);
    setSuccess("Task deleted successfully.");
    setDeletingTaskId(null);
  }

  if (tasks === null && !error) return <main className="loading-screen">Loading tasks...</main>;

  return (
    <section className="leads-content">
      <div className="leads-header">
        <div><p className="eyebrow">Admin workspace</p><h1>Tasks</h1></div>
        <Link className="submit-button add-customer-button" href="/admin/tasks/new">+ Create Task</Link>
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}
      {success && <p className={styles.successMessage} role="status">{success}</p>}
      <div className={`leads-table-wrap ${styles.adminTableWrap}`} role="region" aria-label="Admin Tasks table">
        <table className={`leads-table ${styles.adminTable}`}>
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
                <td>
                  <div className={styles.actions}>
                    <Link
                      className={styles.iconButton}
                      href={`/admin/tasks/${task.task_id}/edit`}
                      aria-label={`Edit task: ${task.title}`}
                      title="Edit task"
                    >
                      <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                        <path d="M12 20h9" />
                        <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L8 18l-4 1 1-4Z" />
                      </svg>
                    </Link>
                    <button
                      className={styles.iconButton}
                      type="button"
                      aria-label={`Delete task: ${task.title}`}
                      title="Delete task"
                      disabled={deletingTaskId === task.task_id}
                      onClick={() => deleteTask(task)}
                    >
                      <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                        <path d="M3 6h18" />
                        <path d="M8 6V4h8v2" />
                        <path d="m19 6-1 14H6L5 6" />
                        <path d="M10 11v5M14 11v5" />
                      </svg>
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}