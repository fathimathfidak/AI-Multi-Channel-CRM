"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import TaskForm from "../../TaskForm";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";
type Task = { assigned_to: number[]; title: string; description: string | null; task_type: number; priority: number; status: number };

export default function EditBusinessManagerTask() {
  const params = useParams<{ id: string }>();
  const [task, setTask] = useState<Task | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    fetch(`${apiUrl}/business-manager/tasks/${params.id}`, { headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` } })
      .then(async (response) => { if (!response.ok) throw new Error(); setTask((await response.json()).task); })
      .catch(() => setError("This task could not be loaded."));
  }, [params.id]);
  if (!task && !error) return <main className="staff-loading">Loading task...</main>;
  return <section className="staff-content"><div className="staff-page-heading"><div><span className="staff-kicker">Team operations</span><h2>Edit Task</h2><p>Update the task and its assigned Sales Persons.</p></div></div>{error && <p className="staff-error">{error}</p>}{task && <TaskForm mode="edit" taskId={params.id} initialTask={task} />}</section>;
}
