"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import AppSidebar from "../components/AppSidebar";
import Footer from "../components/Footer";
import {
  formatISTDateTime,
  formatLegacyDateTime,
  isStandardizedTimestamp,
  TimestampMetadata,
} from "../../lib/dateTime";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";

type Role = "business-manager" | "sales-person";
type User = { user_id: number; first_name: string; last_name?: string | null; email: string; user_type_id: number };
type Notification = {
  notification_id: number;
  type: number;
  lead_id: number | null;
  task_id: number | null;
  follow_up_id?: number | null;
  title: string;
  message: string;
  created_at: string;
  is_read: boolean;
  read_at: string | null;
  timestamp_metadata?: TimestampMetadata;
};
type NotificationFilter = "all" | "unread";

export default function StaffShell({ role, children }: { role: Role; children: React.ReactNode }) {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [checking, setChecking] = useState(true);
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [notificationPanelOpen, setNotificationPanelOpen] = useState(false);
  const [notificationFilter, setNotificationFilter] = useState<NotificationFilter>("all");
  const [notificationError, setNotificationError] = useState("");
  const notificationRequestRef = useRef(false);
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
    let active = true;
    const loadNotifications = async () => {
      if (notificationRequestRef.current) return;
      notificationRequestRef.current = true;
      try {
        const token = sessionStorage.getItem("access_token");
        if (!token) return;
        const response = await fetch(
          `${apiUrl}/sales-person/notifications?unread_only=false&limit=100`,
          { headers: { Authorization: `Bearer ${token}` } },
        );
        if (!response.ok) throw new Error("Notifications could not be loaded.");
        const body = await response.json();
        if (!active) return;
        setNotifications(body.notifications);
        setUnreadCount(body.unread_count);
        setNotificationError("");
      } catch {
        if (active) setNotificationError("Notifications could not be loaded.");
      } finally {
        notificationRequestRef.current = false;
      }
    };

    void loadNotifications();
    const interval = window.setInterval(() => void loadNotifications(), 30_000);
    return () => {
      active = false;
      window.clearInterval(interval);
    };
  }, [role, user]);

  async function setNotificationReadState(notificationId: number, isRead: boolean) {
    const token = sessionStorage.getItem("access_token");
    if (!token) {
      setNotificationError("Your session has expired. Please sign in again.");
      return false;
    }
    try {
      const response = await fetch(
        `${apiUrl}/sales-person/notifications/${notificationId}/${isRead ? "read" : "unread"}`,
        { method: "PATCH", headers: { Authorization: `Bearer ${token}` } },
      );
      if (!response.ok) throw new Error();
      setNotifications((current) => current.map((notification) => (
        notification.notification_id === notificationId
          ? { ...notification, is_read: isRead, read_at: isRead ? new Date().toISOString() : null }
          : notification
      )));
      setUnreadCount((current) => Math.max(0, current + (isRead ? -1 : 1)));
      setNotificationError("");
      return true;
    } catch {
      setNotificationError("The notification state could not be updated.");
      return false;
    }
  }

  async function viewNotification(notification: Notification) {
    if (!notification.is_read && !(await setNotificationReadState(notification.notification_id, true))) {
      return;
    }
    setNotificationPanelOpen(false);
    if (notification.task_id !== null) {
      router.push(`/sales-person/tasks/${notification.task_id}`);
    } else if (notification.lead_id !== null) {
      router.push(`/sales-person/messages?lead_id=${notification.lead_id}`);
    } else {
      router.push("/sales-person/leads");
    }
  }

  function signOut() {
    sessionStorage.removeItem("access_token");
    router.replace("/staff-login");
  }

  const visibleNotifications = notificationFilter === "unread"
    ? notifications.filter((notification) => !notification.is_read)
    : notifications;

  if (checking || !user) return <main className="staff-loading">Verifying secure access...</main>;

  return (
    <main className="staff-app-shell">
      <AppSidebar user={user} onSignOut={signOut} />
      <section className="staff-main">
        <header className="staff-header">
          <div><span className="staff-kicker">{title} workspace</span></div>
          <div className="staff-header-actions">
            {role === "sales-person" && (
              <div className="staff-notification-control">
                <button
                  className="staff-notification-bell"
                  type="button"
                  aria-label={`Notifications, ${unreadCount} unread`}
                  aria-expanded={notificationPanelOpen}
                  onClick={() => setNotificationPanelOpen((open) => !open)}
                >
                  <svg aria-hidden="true" viewBox="0 0 24 24">
                    <path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9" />
                    <path d="M10 21h4" />
                  </svg>
                  {unreadCount > 0 && <span className="staff-notification-count">{unreadCount > 99 ? "99+" : unreadCount}</span>}
                </button>
                {notificationPanelOpen && (
                  <section className="staff-notification-panel" aria-label="Notifications">
                    <div className="staff-notification-panel-heading">
                      <div>
                        <strong>Notifications</strong>
                        <span>{unreadCount} unread</span>
                      </div>
                      <button
                        type="button"
                        className="staff-notification-close"
                        aria-label="Close notifications"
                        onClick={() => setNotificationPanelOpen(false)}
                      >
                        ×
                      </button>
                    </div>
                    <div className="staff-notification-filters" aria-label="Notification filter">
                      <button
                        type="button"
                        className={notificationFilter === "all" ? "is-active" : ""}
                        onClick={() => setNotificationFilter("all")}
                      >
                        All
                      </button>
                      <button
                        type="button"
                        className={notificationFilter === "unread" ? "is-active" : ""}
                        onClick={() => setNotificationFilter("unread")}
                      >
                        Unread
                      </button>
                    </div>
                    {notificationError && <p className="staff-notification-error" role="alert">{notificationError}</p>}
                    <div className="staff-notification-list">
                      {visibleNotifications.length === 0 ? (
                        <p className="staff-notification-empty">
                          {notificationFilter === "unread" ? "You have no unread notifications." : "No notifications yet."}
                        </p>
                      ) : visibleNotifications.map((notification) => (
                        <article
                          className={`staff-notification-item${notification.is_read ? "" : " is-unread"}`}
                          key={notification.notification_id}
                        >
                          <button
                            type="button"
                            className="staff-notification-content"
                            onClick={() => void viewNotification(notification)}
                          >
                            <span className="staff-notification-title">{notification.title}</span>
                            <span className="staff-notification-message">{notification.message}</span>
                            <time dateTime={notification.created_at}>
                              {isStandardizedTimestamp(
                                notification.timestamp_metadata,
                                "created_at",
                              )
                                ? formatISTDateTime(notification.created_at)
                                : formatLegacyDateTime(notification.created_at)}
                            </time>
                          </button>
                          <button
                            type="button"
                            className="staff-notification-state"
                            onClick={() => void setNotificationReadState(
                              notification.notification_id,
                              !notification.is_read,
                            )}
                          >
                            Mark {notification.is_read ? "unread" : "read"}
                          </button>
                        </article>
                      ))}
                    </div>
                  </section>
                )}
              </div>
            )}
            <span className="staff-secure-status"><i /> Secure session</span>
          </div>
        </header>
        {children}
        <Footer />
      </section>
    </main>
  );
}
