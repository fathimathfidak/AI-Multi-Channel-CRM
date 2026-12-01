"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import {
  formatISTDateTime,
  formatISTTime,
  TimestampMetadata,
} from "../../lib/dateTime";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";

type DashboardPeriod = "this_month" | "last_month" | "this_week" | "this_year";

type DashboardData = {
  manager: { first_name: string; last_name: string | null };
  period: DashboardPeriod;
  summary: {
    total_salespersons: number;
    total_assigned_leads: number;
    new_leads: number;
    pending_leads: number;
    converted_leads: number;
  };
  pipeline: Array<{ label: string; count: number; percentage: number }>;
  pipeline_basis: string;
  salespersons: Array<{
    user_id: number;
    first_name: string;
    last_name: string | null;
    total_assigned_leads: number;
    pending_leads: number;
    converted_leads: number;
    followups: number;
  }>;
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
      salesperson_id: number | null;
      salespersons: string | null;
    }>;
  };
  tasks: Array<{
    task_id: number;
    title: string;
    description: string | null;
    status: number;
    created_at: string;
    completed_at: string | null;
    task_type_name: string;
    priority_name: string;
    salespersons: string | null;
    timestamp_metadata?: TimestampMetadata;
  }>;
  recent_activities: Array<{
    id: string;
    activity_type: "lead_assigned" | "followup_reminder" | "task_assigned" | "task_completed";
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

const pipelineColors = ["#92a85a", "#63834a", "#648c78", "#d9ddc3"];

function authHeaders() {
  return { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` };
}

function formatNumber(value: number) {
  return value.toLocaleString("en-IN");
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
    people: <><circle cx="9" cy="8" r="3" /><path d="M3.5 19c.5-3 2.2-4.5 5.5-4.5s5 1.5 5.5 4.5M16 11a3 3 0 1 0 0-6M17 15c2.2.3 3.4 1.6 3.8 4" /></>,
    leads: <><rect x="4" y="4" width="16" height="16" rx="2" /><path d="M8 9h8M8 13h5M8 17h3" /></>,
    new: <><path d="M12 5v14M5 12h14" /></>,
    pending: <><circle cx="12" cy="12" r="8.5" /><path d="M12 7v5l3 2" /></>,
    converted: <><path d="m5 12 4.5 4.5L19 7" /></>,
    pipeline: <><path d="M4 19V9M10 19V5M16 19v-7M22 19H2" /></>,
    followups: <><rect x="4" y="5" width="16" height="16" rx="2" /><path d="M8 3v4M16 3v4M4 10h16M8 14h3M8 17h6" /></>,
    tasks: <><circle cx="12" cy="12" r="9" /><path d="m7.5 12 3 3 6-6" /></>,
    activity: <><path d="m13 2-9 12h7l-1 8 10-13h-7l1-7Z" /></>,
    calendar: <><rect x="3" y="5" width="18" height="16" rx="2" /><path d="M16 3v4M8 3v4M3 10h18" /></>,
  };
  return <svg aria-hidden="true" viewBox="0 0 24 24">{paths[name] ?? paths.activity}</svg>;
}

export default function BusinessManagerDashboard() {
  const router = useRouter();
  const [period, setPeriod] = useState<DashboardPeriod>("this_month");
  const [dashboard, setDashboard] = useState<DashboardData | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");
  const [retryVersion, setRetryVersion] = useState(0);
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
    if (!sessionStorage.getItem("access_token")) {
      router.replace("/");
      return;
    }

    const controller = new AbortController();
    async function loadDashboard() {
      setIsLoading(true);
      setError("");
      try {
        const response = await fetch(
          `${apiUrl}/business-manager/dashboard?period=${period}`,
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
  }, [period, retryVersion, router]);

  const pipelineStyle = useMemo(() => {
    const entries = dashboard?.pipeline ?? [];
    const total = entries.reduce((sum, entry) => sum + entry.count, 0);
    if (!total) return "conic-gradient(#e7e9d9 0% 100%)";
    let offset = 0;
    const stops = entries.map((entry, index) => {
      const start = offset;
      offset += entry.count * 100 / total;
      return `${pipelineColors[index % pipelineColors.length]} ${start}% ${offset}%`;
    });
    return `conic-gradient(${stops.join(", ")})`;
  }, [dashboard]);

  const todayFollowups = dashboard?.followups.today ?? [];

  if (isLoading && !dashboard) {
    return (
      <section className="bm-dashboard" aria-live="polite">
        <div className="bm-dashboard-state">Loading your team dashboard...</div>
      </section>
    );
  }

  if (!dashboard) {
    return (
      <section className="bm-dashboard">
        <div className="bm-dashboard-state" role="alert">
          <p>{error || "Dashboard data could not be loaded."}</p>
          <button type="button" onClick={() => setRetryVersion((current) => current + 1)}>
            Try again
          </button>
        </div>
      </section>
    );
  }

  const cards = [
    { label: "Total Salespersons", value: dashboard.summary.total_salespersons, icon: "people", tone: "olive" },
    { label: "Total Assigned Leads", value: dashboard.summary.total_assigned_leads, icon: "leads", tone: "green" },
    { label: "New Leads", value: dashboard.summary.new_leads, icon: "new", tone: "sage" },
    { label: "Pending Leads", value: dashboard.summary.pending_leads, icon: "pending", tone: "amber" },
    { label: "Converted Leads", value: dashboard.summary.converted_leads, icon: "converted", tone: "forest" },
  ];

  return (
    <section className="bm-dashboard">
      <header className="bm-dashboard-header">
        <div className="bm-dashboard-intro">
          <p className="bm-dashboard-kicker">Team overview</p>
          <h1>{greeting}, {dashboard.manager.first_name}!</h1>
          <p className="bm-dashboard-summary">
            {todayLabel} · Your team has {formatNumber(dashboard.summary.total_assigned_leads)} active assigned leads
            {" "}across {formatNumber(dashboard.summary.total_salespersons)} Sales Persons.
          </p>
        </div>
        <label className="bm-dashboard-period">
          <DashboardIcon name="calendar" />
          <select
            aria-label="Reporting period"
            value={period}
            onChange={(event) => setPeriod(event.target.value as DashboardPeriod)}
          >
            {Object.entries(periodLabels).map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </select>
        </label>
      </header>

      {error && <p className="bm-dashboard-error" role="alert">{error}</p>}

      <div className="bm-dashboard-kpis">
        {cards.map((card) => (
          <article className={`bm-dashboard-card bm-dashboard-kpi tone-${card.tone}`} key={card.label}>
            <span className="bm-dashboard-icon"><DashboardIcon name={card.icon} /></span>
            <span className="bm-dashboard-kpi-copy">
              <strong>{formatNumber(card.value)}</strong>
              <span>{card.label}</span>
            </span>
          </article>
        ))}
      </div>

      <div className="bm-dashboard-grid">
        <div className="bm-dashboard-column bm-dashboard-column-primary">
        <article className="bm-dashboard-card bm-dashboard-pipeline">
          <div className="bm-dashboard-panel-heading">
            <div className="bm-dashboard-title">
              <DashboardIcon name="pipeline" />
              <div><p>Team performance</p><h2>Team Lead Pipeline</h2></div>
            </div>
          </div>
          <div className="bm-pipeline-content">
            <div
              className="bm-pipeline-donut"
              style={{ background: pipelineStyle }}
              role="img"
              aria-label={`${dashboard.summary.total_assigned_leads} assigned leads: ${dashboard.pipeline.map((entry) => `${entry.label} ${entry.count} (${entry.percentage}%)`).join(", ")}`}
            >
              <div><strong>{formatNumber(dashboard.summary.total_assigned_leads)}</strong><span>Assigned leads</span></div>
            </div>
            <ul className="bm-pipeline-legend">
              {dashboard.pipeline.map((entry, index) => (
                <li key={entry.label}>
                  <span className="bm-legend-dot" style={{ background: pipelineColors[index % pipelineColors.length] }} />
                  <span>{entry.label}</span>
                  <strong>{formatNumber(entry.count)} <small>({entry.percentage}%)</small></strong>
                </li>
              ))}
            </ul>
          </div>
          <p className="bm-dashboard-note">
            Contacted and In Progress are based on completed and open follow-up records. Converted means a sale is linked; the CRM does not store a separate Lost lead status.
          </p>
        </article>
        <article className="bm-dashboard-card bm-dashboard-salespersons">
          <div className="bm-dashboard-panel-heading">
            <div className="bm-dashboard-title">
              <DashboardIcon name="people" />
              <div><p>Team directory</p><h2>My Salespersons</h2></div>
            </div>
            <a className="bm-dashboard-link" href="/business-manager/sales-persons">View All <span aria-hidden="true">→</span></a>
          </div>
          {dashboard.salespersons.length ? (
            <div className="bm-salespersons-table-wrap">
              <table className="bm-salespersons-table">
                <thead>
                  <tr>
                    <th>Salesperson</th>
                    <th>Assigned Leads</th>
                    <th>Pending</th>
                    <th>Converted</th>
                    <th>Follow-ups</th>
                    <th aria-label="Actions" />
                  </tr>
                </thead>
                <tbody>
                  {dashboard.salespersons.map((person) => (
                    <tr key={person.user_id}>
                      <td><span className="bm-salesperson-name"><i>{person.first_name.charAt(0)}</i>{person.first_name} {person.last_name || ""}</span></td>
                      <td>{formatNumber(person.total_assigned_leads)}</td>
                      <td>{formatNumber(person.pending_leads)}</td>
                      <td>{formatNumber(person.converted_leads)}</td>
                      <td>{formatNumber(person.followups)}</td>
                      <td><a href={`/business-manager/sales-persons/${person.user_id}/leads`}>View details</a></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="bm-dashboard-empty">No active Sales Persons are assigned to your team.</p>
          )}
        </article>
          </div>

        <div className="bm-dashboard-column bm-dashboard-column-secondary">
        <article className="bm-dashboard-card bm-dashboard-tasks">
          <div className="bm-dashboard-panel-heading">
            <div className="bm-dashboard-title">
              <DashboardIcon name="tasks" />
              <div><p>Work management</p><h2>Team Tasks</h2></div>
            </div>
            <a className="bm-dashboard-link" href="/business-manager/tasks">View All <span aria-hidden="true">→</span></a>
          </div>
          {dashboard.tasks.length ? (
            <ul className="bm-task-list">
              {dashboard.tasks.map((task) => (
                <li key={task.task_id}>
                  <div className="bm-task-copy">
                    <strong>{task.title}</strong>
                    <span>{task.description || task.task_type_name}</span>
                    <small>{task.salespersons || "Assigned team"} · {task.priority_name}</small>
                  </div>
                  <span className={`bm-task-status${task.status === 1 ? " is-complete" : ""}`}>
                    {task.status === 1 ? "Completed" : "Pending"}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="bm-dashboard-empty">No tasks assigned to your active team.</p>
          )}
        </article>

        <article className="bm-dashboard-card bm-dashboard-activities">
          <div className="bm-dashboard-panel-heading">
            <div className="bm-dashboard-title">
              <DashboardIcon name="activity" />
              <div><p>Latest updates</p><h2>Recent Activities</h2></div>
            </div>
          </div>
          {dashboard.recent_activities.length ? (
            <ul className="bm-activity-list">
              {dashboard.recent_activities.map((activity) => (
                <li key={activity.id}>
                  <span className={`bm-activity-icon is-${activity.activity_type}`}>
                    {activity.activity_type === "task_completed" ? "✓" : "+"}
                  </span>
                  <span>{activity.description}</span>
                  <time dateTime={activity.created_at}>{formatDateTime(activity.created_at, activity.timestamp_metadata)}</time>
                </li>
              ))}
            </ul>
          ) : (
            <p className="bm-dashboard-empty">No recent team activities to show.</p>
          )}
        </article>
        <article className="bm-dashboard-card bm-dashboard-followups">
          <div className="bm-dashboard-panel-heading">
            <div className="bm-dashboard-title">
              <DashboardIcon name="followups" />
              <div><p>Team activity</p><h2>Team Follow-ups</h2></div>
            </div>
          </div>
          <div className="bm-followup-stats">
            <div><strong>{formatNumber(dashboard.followups.pending)}</strong><span>Pending</span></div>
            <div className="is-overdue"><strong>{formatNumber(dashboard.followups.overdue)}</strong><span>Overdue</span></div>
            <div className="is-completed"><strong>{formatNumber(dashboard.followups.completed)}</strong><span>Completed</span></div>
          </div>
          <p className="bm-followup-period-note">
            Completed follow-ups scheduled in {periodLabels[period].toLowerCase()}.
          </p>
          <h3 className="bm-dashboard-subheading">
            Today&apos;s Follow-ups <span>{formatNumber(dashboard.followups.today_count)}</span>
          </h3>
          {todayFollowups.length ? (
            <div className="bm-followup-list">
              {todayFollowups.map((followup) => (
                <article className="bm-followup-row" key={followup.follow_id}>
                  <a href={followup.salesperson_id
                    ? `/business-manager/sales-persons/${followup.salesperson_id}/leads`
                    : "/business-manager/sales-persons"}>
                    {followup.lead_name}
                    <span>{followup.salespersons || "Team lead"}</span>
                  </a>
                  <span>{followup.followup_type || "Follow-up"}</span>
                  <time dateTime={followup.scheduled_at}>{formatTime(followup.scheduled_at, followup.timestamp_metadata)}</time>
                  <span className={`bm-status-pill${followup.is_overdue ? " is-overdue" : ""}`}>
                    {followup.status}
                  </span>
                </article>
              ))}
            </div>
          ) : (
            <p className="bm-dashboard-empty">No follow-ups due today.</p>
          )}
        </article>
        </div>
      </div>
    </section>
  );
}
