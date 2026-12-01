"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  formatISTDateTime,
  formatISTTime,
  TimestampMetadata,
} from "../../lib/dateTime";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";

type DashboardPeriod = "this_month" | "last_month" | "this_week" | "this_year";

type DashboardData = {
  salesperson: { first_name: string; last_name: string | null };
  period: DashboardPeriod;
  summary: {
    total_leads: number;
    new_leads: number;
    pending_leads: number;
    converted_leads: number;
  };
  followups: {
    pending: number;
    overdue: number;
    completed: number;
    today_count: number;
    completed_period_basis: "scheduled_date";
    today: Array<{
      follow_id: number;
      lead_id: number;
      lead_name: string;
      followup_type: string | null;
      scheduled_at: string;
      status: string;
      timestamp_metadata?: TimestampMetadata;
      is_overdue: boolean;
      is_today: boolean;
    }>;
  };
  pipeline: Array<{ label: string; count: number; percentage: number }>;
  pending_tasks: Array<{
    task_id: number;
    title: string;
    description: string | null;
    status: number;
    created_at: string;
    task_type_name: string;
    priority_name: string;
    timestamp_metadata?: TimestampMetadata;
  }>;
  recent_activities: Array<{
    id: string;
    activity_type: "lead_assigned" | "task_assigned" | "task_completed";
    description: string;
    created_at: string;
    lead_id: number | null;
    task_id: number | null;
    timestamp_metadata?: TimestampMetadata;
  }>;
};

const periodLabels: Record<DashboardPeriod, string> = {
  this_month: "This Month",
  last_month: "Last Month",
  this_week: "This Week",
  this_year: "This Year",
};

function authHeaders() {
  const token = sessionStorage.getItem("access_token");
  return { Authorization: "Bearer " + token };
}

function formatDateTime(value: string, metadata?: TimestampMetadata) {
  if (metadata?.created_at === "utc-v1") return formatISTDateTime(value);
  return new Intl.DateTimeFormat("en-IN", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value));
}

function formatTime(value: string, metadata?: TimestampMetadata) {
  if (metadata?.scheduled_at === "utc-v1") return formatISTTime(value);
  return new Intl.DateTimeFormat("en-IN", {
    hour: "numeric",
    minute: "2-digit",
  }).format(new Date(value));
}

function getLocalGreeting() {
  const hour = Number(new Intl.DateTimeFormat("en-US", {
    hour: "2-digit",
    hourCycle: "h23",
    timeZone: "Asia/Kolkata",
  }).format(new Date()));
  if (hour >= 5 && hour < 12) return "Good Morning";
  if (hour >= 12 && hour < 17) return "Good Afternoon";
  if (hour >= 17 && hour < 21) return "Good Evening";
  return "Good Night";
}

function DashboardIcon({ name }: { name: string }) {
  const paths: Record<string, React.ReactNode> = {
    leads: <><circle cx="9" cy="8" r="3" /><path d="M3.5 19c.5-3 2.2-4.5 5.5-4.5s5 1.5 5.5 4.5M16 11a3 3 0 1 0 0-6M17 15c2.2.3 3.4 1.6 3.8 4" /></>,
    new: <><path d="M12 5v14M5 12h14" /></>,
    pending: <><circle cx="12" cy="12" r="8.5" /><path d="M12 7v5l3 2" /></>,
    converted: <><path d="m5 12 4.5 4.5L19 7" /></>,
    followups: <><rect x="4" y="5" width="16" height="16" rx="2" /><path d="M8 3v4M16 3v4M4 10h16M8 14h3M8 17h6" /></>,
    pipeline: <><path d="M4 19V9M10 19V5M16 19v-7M22 19H2" /></>,
    tasks: <><circle cx="12" cy="12" r="9" /><path d="m7.5 12 3 3 6-6" /></>,
    activity: <><path d="m13 2-9 12h7l-1 8 10-13h-7l1-7Z" /></>,
    calendar: <><rect x="3" y="5" width="18" height="16" rx="2" /><path d="M16 3v4M8 3v4M3 10h18" /></>,
  };
  return <svg aria-hidden="true" viewBox="0 0 24 24">{paths[name] ?? paths.activity}</svg>;
}

export default function SalesPersonDashboard() {
  const router = useRouter();
  const [period, setPeriod] = useState<DashboardPeriod>("this_month");
  const [dashboard, setDashboard] = useState<DashboardData | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");
  const [refreshVersion, setRefreshVersion] = useState(0);
  const [savingTaskId, setSavingTaskId] = useState<number | null>(null);
  const [taskError, setTaskError] = useState("");
  const [greeting, setGreeting] = useState("Good Morning");
  const [todayLabel, setTodayLabel] = useState("");

  useEffect(() => {
    const updateGreeting = () => setGreeting(getLocalGreeting());
    const updateGreetingWhenVisible = () => {
      if (document.visibilityState === "visible") updateGreeting();
    };

    const now = new Date();
    updateGreeting();
    setTodayLabel(new Intl.DateTimeFormat("en-IN", {
      weekday: "long",
      day: "numeric",
      month: "long",
      year: "numeric",
    }).format(now));

    const intervalId = window.setInterval(updateGreeting, 60_000);
    document.addEventListener("visibilitychange", updateGreetingWhenVisible);

    return () => {
      window.clearInterval(intervalId);
      document.removeEventListener("visibilitychange", updateGreetingWhenVisible);
    };
  }, []);

  useEffect(() => {
    const token = sessionStorage.getItem("access_token");
    if (!token) {
      router.replace("/");
      return;
    }

    const controller = new AbortController();
    async function loadDashboard() {
      setIsLoading(true);
      setError("");
      try {
        const response = await fetch(
          `${apiUrl}/sales-person/dashboard?period=${period}`,
          { headers: authHeaders(), signal: controller.signal },
        );
        const body = await response.json().catch(() => ({}));
        if (!response.ok) {
          throw new Error(body.detail || "Dashboard data could not be loaded.");
        }
        setDashboard(body as DashboardData);
      } catch (loadError) {
        if (controller.signal.aborted) return;
        setError(
          loadError instanceof Error
            ? loadError.message
            : "Dashboard data could not be loaded.",
        );
      } finally {
        if (!controller.signal.aborted) setIsLoading(false);
      }
    }

    void loadDashboard();
    return () => controller.abort();
  }, [period, refreshVersion, router]);

  async function completeTask(taskId: number) {
    setSavingTaskId(taskId);
    setTaskError("");
    try {
      const response = await fetch(`${apiUrl}/sales-person/tasks/${taskId}`, {
        method: "PATCH",
        headers: {
          ...authHeaders(),
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ status: 1 }),
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(body.detail || "The task could not be completed.");
      }
      setRefreshVersion((current) => current + 1);
    } catch (saveError) {
      setTaskError(
        saveError instanceof Error
          ? saveError.message
          : "The task could not be completed.",
      );
    } finally {
      setSavingTaskId(null);
    }
  }

  if (!dashboard && isLoading) {
    return (
      <section className="staff-content sales-dashboard">
        <div className="sales-dashboard-state">Loading your dashboard...</div>
      </section>
    );
  }

  if (!dashboard) {
    return (
      <section className="staff-content sales-dashboard">
        <div className="sales-dashboard-state" role="alert">
          <p>{error || "Dashboard data could not be loaded."}</p>
          <button type="button" onClick={() => setRefreshVersion((current) => current + 1)}>
            Try again
          </button>
        </div>
      </section>
    );
  }

  const cards = [
    { label: "My Total Leads", value: dashboard.summary.total_leads, icon: "leads", tone: "olive" },
    { label: "New Leads", value: dashboard.summary.new_leads, icon: "new", tone: "lime" },
    { label: "Pending Leads", value: dashboard.summary.pending_leads, icon: "pending", tone: "gold" },
    { label: "Converted Leads", value: dashboard.summary.converted_leads, icon: "converted", tone: "green" },
  ];
  const chartColors = ["#6e8f46", "#e7b749"];
  let chartOffset = 0;
  const chartSegments = dashboard.pipeline.map((entry, index) => {
    const start = chartOffset;
    chartOffset += entry.percentage;
    return `${chartColors[index % chartColors.length]} ${start}% ${chartOffset}%`;
  });
  const chartStyle = dashboard.summary.total_leads
    ? `conic-gradient(${chartSegments.join(", ")})`
    : "conic-gradient(#dce2d5 0% 100%)";
  const todayFollowups = dashboard.followups.today;

  return (
    <section className="staff-content sales-dashboard">
      <header className="sales-dashboard-header">
        <div className="sales-dashboard-intro">
          <p className="sales-dashboard-kicker">Personal overview</p>
          <h1>{greeting}, {dashboard.salesperson.first_name}!</h1>
          <p className="sales-dashboard-subtitle">
            {todayLabel} <span aria-hidden="true">·</span> You have{" "}
            <strong>{dashboard.followups.today_count}</strong>{" "}
            follow-ups today and{" "}
            <strong className="sales-overdue-text">{dashboard.followups.overdue}</strong>{" "}
            overdue.
          </p>
        </div>
        <label className="sales-dashboard-period">
          <DashboardIcon name="calendar" />
          <span className="sales-visually-hidden">Reporting period</span>
          <select
            value={period}
            onChange={(event) => setPeriod(event.target.value as DashboardPeriod)}
          >
            {Object.entries(periodLabels).map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </select>
        </label>
      </header>

      {error && <p className="sales-dashboard-inline-error" role="alert">{error}</p>}

      <div className="sales-dashboard-kpis">
        {cards.map((card) => (
          <article className={`sales-dashboard-card sales-dashboard-kpi tone-${card.tone}`} key={card.label}>
            <span className="sales-dashboard-icon"><DashboardIcon name={card.icon} /></span>
            <span className="sales-dashboard-kpi-copy">
              <strong>{card.value.toLocaleString("en-IN")}</strong>
              <span>{card.label}</span>
            </span>
          </article>
        ))}
      </div>

      <div className="sales-dashboard-grid">
        <article className="sales-dashboard-card sales-dashboard-followups">
          <div className="sales-dashboard-panel-heading">
            <div className="sales-dashboard-title">
              <DashboardIcon name="followups" />
              <h2>My Follow-ups</h2>
            </div>
          </div>
          <div className="sales-followup-stats">
            <div><strong>{dashboard.followups.pending}</strong><span>Pending</span></div>
            <div className="is-overdue"><strong>{dashboard.followups.overdue}</strong><span>Overdue</span></div>
            <div className="is-completed"><strong>{dashboard.followups.completed}</strong><span>Completed</span></div>
          </div>
          <p className="sales-followup-period-note">
            Completed follow-ups scheduled in {periodLabels[period].toLowerCase()}.
          </p>
          <h3 className="sales-dashboard-subheading">Today&apos;s Follow-ups</h3>
          {todayFollowups.length ? (
            <div className="sales-followup-list">
              {todayFollowups.map((followup) => (
                <article className="sales-followup-row" key={followup.follow_id}>
                  <a
                    className="sales-followup-lead"
                    href={`/sales-person/messages?lead_id=${followup.lead_id}`}
                  >
                    {followup.lead_name}
                    <span>Open conversation</span>
                  </a>
                  <span className="sales-followup-type">
                    {(followup.followup_type || "Follow-up").replace(/^WHATS UP$/i, "WhatsApp")}
                  </span>
                  <time dateTime={followup.scheduled_at}>{formatTime(followup.scheduled_at, followup.timestamp_metadata)}</time>
                  <span className={`sales-status-pill${followup.is_overdue ? " is-overdue" : ""}`}>
                    {followup.status}
                  </span>
                </article>
              ))}
            </div>
          ) : (
            <p className="sales-dashboard-empty">No follow-ups due today.</p>
          )}
        </article>

        <article className="sales-dashboard-card sales-dashboard-pipeline">
          <div className="sales-dashboard-panel-heading">
            <div className="sales-dashboard-title">
              <DashboardIcon name="pipeline" />
              <h2>Personal Pipeline</h2>
            </div>
            <a className="sales-dashboard-link" href="/sales-person/leads">View Details <span aria-hidden="true">→</span></a>
          </div>
          <div className="sales-pipeline-content">
            <div
              className="sales-pipeline-donut"
              style={{ background: chartStyle }}
              role="img"
              aria-label={`${dashboard.summary.total_leads} assigned leads: ${dashboard.pipeline.map((entry) => `${entry.label} ${entry.count} (${entry.percentage}%)`).join(", ")}`}
            >
              <div><strong>{dashboard.summary.total_leads}</strong><span>Total Leads</span></div>
            </div>
            <ul className="sales-pipeline-legend">
              {dashboard.pipeline.map((entry, index) => (
                <li key={entry.label}>
                  <span className="sales-legend-dot" style={{ background: chartColors[index % chartColors.length] }} />
                  <span>{entry.label}</span>
                  <strong>{entry.count.toLocaleString("en-IN")} <small>({entry.percentage}%)</small></strong>
                </li>
              ))}
            </ul>
          </div>
          <p className="sales-pipeline-note">Conversion is based on whether a sale is linked to the lead.</p>
        </article>

        <article className="sales-dashboard-card sales-dashboard-tasks">
          <div className="sales-dashboard-panel-heading">
            <div className="sales-dashboard-title">
              <DashboardIcon name="tasks" />
              <h2>Pending Tasks</h2>
            </div>
            <a className="sales-dashboard-link" href="/sales-person/tasks">View All <span aria-hidden="true">→</span></a>
          </div>
          {taskError && <p className="sales-dashboard-inline-error" role="alert">{taskError}</p>}
          {dashboard.pending_tasks.length ? (
            <ul className="sales-task-list">
              {dashboard.pending_tasks.map((task) => (
                <li key={task.task_id}>
                  <button
                    className="sales-task-complete"
                    type="button"
                    aria-label={`Complete task: ${task.title}`}
                    disabled={savingTaskId !== null}
                    onClick={() => void completeTask(task.task_id)}
                  />
                  <div className="sales-task-copy">
                    <strong>{task.title}</strong>
                    <span>{task.description || task.task_type_name}</span>
                  </div>
                  <span className="sales-task-priority">{task.priority_name}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="sales-dashboard-empty">You have no pending tasks.</p>
          )}
        </article>

        <article className="sales-dashboard-card sales-dashboard-activities">
          <div className="sales-dashboard-panel-heading">
            <div className="sales-dashboard-title">
              <DashboardIcon name="activity" />
              <h2>Recent Activities</h2>
            </div>
          </div>
          {dashboard.recent_activities.length ? (
            <ul className="sales-activity-list">
              {dashboard.recent_activities.map((activity) => (
                <li key={activity.id}>
                  <span className={`sales-activity-icon is-${activity.activity_type}`}>
                    {activity.activity_type === "task_completed" ? "✓" : "+"}
                  </span>
                  <span className="sales-activity-description">{activity.description}</span>
                  <time dateTime={activity.created_at}>{formatDateTime(activity.created_at, activity.timestamp_metadata)}</time>
                </li>
              ))}
            </ul>
          ) : (
            <p className="sales-dashboard-empty">No recent activities to show.</p>
          )}
        </article>
      </div>

      {isLoading && <p className="sales-dashboard-refreshing" role="status">Updating dashboard...</p>}
    </section>
  );
}
