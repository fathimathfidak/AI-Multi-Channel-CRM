"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import AppSidebar from "../components/AppSidebar";
import Footer from "../components/Footer";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";

type Role = "business-manager" | "sales-person";
type User = { user_id: number; first_name: string; last_name?: string | null; email: string; user_type_id: number };
type Notification = { notification_id: number; type: number; lead_id: number | null; task_id: number | null; follow_up_id?: number | null; title: string; message: string };

export default function StaffShell({ role, children }: { role: Role; children: React.ReactNode }) {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [checking, setChecking] = useState(true);
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const notificationRequestRef = useRef(0);
  const endpoint = role === "business-manager" ? "/staff/business-manager/me" : "/staff/sales-person/me";
  const title = role === "business-manager" ? "Business Manager" : "Sales Person";

  useEffect(() => {
    const token = sessionStorage.getItem("access_token");
    if (!token) { router.replace("/staff-login"); return; }
    fetch(`${apiUrl}${endpoint}`, { headers: { Authorization: `Bearer ${token}` } })
      .then(async (response) => {
        if (!response.ok) throw new Error("Unauthorized");
        const body = await response.json();
        setUser(body.user);
      })
      .catch(() => { sessionStorage.removeItem("access_token"); router.replace("/staff-login"); })
      .finally(() => setChecking(false));
  }, [endpoint, router]);

  useEffect(() => {
    if (role !== "sales-person" || !user) return;
    const requestId = ++notificationRequestRef.current;
    fetch(`${apiUrl}/sales-person/notifications`, { headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` } })
      .then(async (response) => {
        if (!response.ok) return;
        const body = await response.json();
        if (requestId !== notificationRequestRef.current) return;
        setNotifications(body.notifications);
      })
      .catch(() => undefined);
  }, [role, user]);

  function markNotificationRead(notificationId: number) {
    return fetch(`${apiUrl}/sales-person/notifications/${notificationId}/read`, { method: "PATCH", headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` } });
  }

  function dismissNotification(notificationId: number) {
    notificationRequestRef.current += 1;
    setNotifications((current) => current.filter((notification) => notification.notification_id !== notificationId));
  }

  async function closeNotification(notificationId: number) {
    dismissNotification(notificationId);
    await markNotificationRead(notificationId);
  }

  async function viewNotification(notification: Notification) {
    const readRequest = markNotificationRead(notification.notification_id);
    dismissNotification(notification.notification_id);
    await readRequest;
    router.push(notification.type === 1
      ? "/sales-person/leads"
      : notification.type === 2
        ? notification.follow_up_id !== null
          ? `/sales-person/follow-ups/${notification.follow_up_id}`
          : "/sales-person/follow-ups"
        : `/sales-person/tasks/${notification.task_id}`);
  }

  function signOut() {
    sessionStorage.removeItem("access_token");
    router.replace("/staff-login");
  }

  if (checking || !user) return <main className="staff-loading">Verifying secure access...</main>;

  return (
    <main className="staff-app-shell">
      <AppSidebar user={user} onSignOut={signOut} />
      <section className="staff-main"><header className="staff-header"><div><span className="staff-kicker">{title} workspace</span></div><span className="staff-secure-status"><i /> Secure session</span></header>{children}<Footer />{notifications.length > 0 && <div className="staff-notification-modal" role="dialog" aria-label="New notification"><div className="staff-notification-card"><span className="staff-kicker">{notifications[0].type === 1 ? "New lead" : notifications[0].type === 2 ? "New follow-up" : "New task"}</span><h2>{notifications[0].title}</h2><p>{notifications[0].message}</p><div className="staff-task-actions"><a className="staff-primary-button" href={notifications[0].type === 1 ? "/sales-person/leads" : notifications[0].type === 2 ? "/sales-person/follow-ups" : `/sales-person/tasks/${notifications[0].task_id}`} onClick={(event) => { event.preventDefault(); void viewNotification(notifications[0]); }}>{notifications[0].type === 1 ? "View Leads" : notifications[0].type === 2 ? "View Follow-Ups" : "View Task"}</a><button className="staff-secondary-button" type="button" onClick={() => closeNotification(notifications[0].notification_id)}>Close</button></div></div></div>}</section>
    </main>
  );
}
