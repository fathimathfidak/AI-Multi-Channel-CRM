"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { formatISTTaskDateTime } from "../../../lib/dateTime";
import styles from "./tasks.module.css";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";
type Task = { task_id: number; title: string; assigned_to_name: string; task_type_name: string; priority_name: string; status: number; created_at: string };

function formatDate(value: string) {
  return formatISTTaskDateTime(value);
}

export default function BusinessManagerTasks() {
  const [tasks, setTasks] = useState<Task[] | null>(null);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [deletingTaskId, setDeletingTaskId] = useState<number | null>(null);
  useEffect(() => {
    fetch(`${apiUrl}/business-manager/tasks`, { headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` } })
      .then(async (response) => { if (!response.ok) throw new Error(); setTasks((await response.json()).tasks); })
      .catch(() => setError("Your tasks could not be loaded."));
  }, []);
  if (tasks === null && !error) return <main className="staff-loading">Loading tasks...</main>;

  async function deleteTask(task: Task) {
    if (!window.confirm(`Delete "${task.title}" and its assignment notifications?`)) return;
    setError("");
    setSuccess("");
    setDeletingTaskId(task.task_id);
    let response: Response;
    try {
      response = await fetch(`${apiUrl}/business-manager/tasks/${task.task_id}`, {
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

  return (
    <section className="staff-content staff-task-page">
      <div className="staff-page-heading">
        <span className="staff-kicker">Team operations</span>
        <div className="staff-task-heading-row">
          <h2>Tasks</h2>
          <Link className="staff-primary-button" href="/business-manager/tasks/new">+ Create Task</Link>
        </div>
        <p>Tasks created for your assigned Sales Persons.</p>
      </div>
      {error && <p className="staff-error" role="alert">{error}</p>}
      {success && <p className={styles.successMessage} role="status">{success}</p>}
      <div
        className={`staff-task-list ${styles.taskList}`}
        role="region"
        aria-label="Business Manager Tasks table"
      >
        <div className={`staff-task-list-header ${styles.taskListHeader}`}>
          <span>Task</span>
          <span>Assigned To</span>
          <span>Type</span>
          <span>Priority</span>
          <span>Status</span>
          <span>Created At</span>
          <span>Actions</span>
        </div>
        {tasks?.length === 0 ? <div className="staff-empty">No tasks created yet.</div> : tasks?.map((task) => (
          <div className={`staff-task-row ${styles.taskRow}`} key={task.task_id}>
            <strong>{task.title}</strong>
            <span>{task.assigned_to_name}</span>
            <span>{task.task_type_name}</span>
            <span>{task.priority_name}</span>
            <span className="staff-task-status">{task.status === 1 ? "Completed" : "Pending"}</span>
            <span>{formatDate(task.created_at)}</span>
            <div className={styles.actions}>
              <Link
                className={styles.iconButton}
                href={`/business-manager/tasks/${task.task_id}/edit`}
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
          </div>
        ))}
      </div>
    </section>
  );
}
