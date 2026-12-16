"use client";

import { useEffect, useRef, useState } from "react";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import {
  datetimeLocalToUtcIso,
  formatISTDateTime,
  isStandardizedTimestamp,
  parseApiDateTime,
  TimestampMetadata,
  toISTDateTimeLocal,
} from "../../../../lib/dateTime";
import CallLeadAction from "../../../components/CallLeadAction";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";

type Lead = {
  [key: string]: unknown;
  name?: string | null;
  company?: string | null;
  email?: string | null;
  phone?: string | null;
  source?: string | null;
  location?: string | null;
  priority?: string | null;
  assigned_to_name?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  market_source_id?: number | null;
  priority_id?: number | null;
  assigned_to_salesperson_id?: number | null;
  ai_lead_score?: number | null;
  ai_lead_classification?: string | null;
  timestamp_metadata?: TimestampMetadata;
};
type FollowUp = {
  follow_id: number;
  title: string;
  status: string;
  scheduled_at: string;
  points_to_discuss: string;
  summary_of_discussion: string;
  completed: boolean;
  timestamp_metadata?: TimestampMetadata;
};
type FollowUpDraft = {
  title: string;
  scheduled_date: string;
  scheduled_time: string;
  points_to_discuss: string;
  summary_of_discussion: string;
  completed: boolean;
};

function formatDate(value: string, standardized = false) {
  if (standardized) return formatISTDateTime(value);
  return new Intl.DateTimeFormat("en-IN", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(parseApiDateTime(value));
}

function followupToDraft(item: FollowUp): FollowUpDraft {
  const scheduled = parseApiDateTime(item.scheduled_at);
  if (Number.isNaN(scheduled.getTime())) {
    return {
      title: item.title,
      scheduled_date: "",
      scheduled_time: "",
      points_to_discuss: item.points_to_discuss,
      summary_of_discussion: item.summary_of_discussion,
      completed: item.completed,
    };
  }
  const localDateTime = isStandardizedTimestamp(
    item.timestamp_metadata,
    "scheduled_at",
  )
    ? toISTDateTimeLocal(item.scheduled_at)
    : new Date(
      scheduled.getTime() - scheduled.getTimezoneOffset() * 60_000,
    ).toISOString().slice(0, 16);
  const [scheduled_date, scheduled_time] = localDateTime.split("T");
  return {
    title: item.title,
    scheduled_date,
    scheduled_time,
    points_to_discuss: item.points_to_discuss,
    summary_of_discussion: item.summary_of_discussion,
    completed: item.completed,
  };
}

export default function AdminLeadDetails() {
  const params = useParams();
  const router = useRouter();
  const searchParams = useSearchParams();
  const leadId = String(params.id);
  const [tab, setTab] = useState(searchParams.get("tab") === "settings" ? "settings" : "summary");
  const [lead, setLead] = useState<Lead | null>(null);
  const [originalLead, setOriginalLead] = useState<Lead | null>(null);
  const [followups, setFollowups] = useState<FollowUp[]>([]);
  const [salesPersons, setSalesPersons] = useState<Array<{ user_id: number; first_name: string; last_name: string | null }>>([]);
  const [sources, setSources] = useState<Array<{ market_source_id: number; name: string }>>([]);
  const [priorities, setPriorities] = useState<Array<{ priority_id: number; name: string }>>([]);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const [isSaving, setIsSaving] = useState(false);
  const savingRef = useRef(false);
  const [addOpen, setAddOpen] = useState(false);
  const [form, setForm] = useState({ title: "", scheduled_at: "", points_to_discuss: "", summary_of_discussion: "" });
  const [editingFollowup, setEditingFollowup] = useState<FollowUp | null>(null);
  const [editFollowupForm, setEditFollowupForm] = useState<FollowUpDraft | null>(null);
  const [editFollowupError, setEditFollowupError] = useState("");
  const [isSavingFollowup, setIsSavingFollowup] = useState(false);
  const followupSavingRef = useRef(false);

  async function load() {
    const token = sessionStorage.getItem("access_token");
    const response = await fetch(`${apiUrl}/admin/leads/${leadId}/details`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (!response.ok) throw new Error("Unable to load lead details");
    const body = await response.json();
    setLead(body.lead);
    setOriginalLead({ ...body.lead });
    setFollowups(body.followups);
  }

  useEffect(() => {
    const token = sessionStorage.getItem("access_token");
    if (!token) {
      router.replace("/");
      return;
    }
    load().catch((loadError) => setError(loadError.message));
    Promise.all([
      fetch(`${apiUrl}/admin/lead-options`, { headers: { Authorization: `Bearer ${token}` } }),
    ]).then(async ([optionsResponse]) => {
      if (!optionsResponse.ok) return;
      const options = await optionsResponse.json();
      setSources(options.market_sources);
      setPriorities(options.priorities);
      setSalesPersons(options.sales_persons);
    }).catch(() => {});
  }, [leadId, router]);

  async function saveSettings(event: React.FormEvent) {
    event.preventDefault();
    if (!lead || !originalLead || savingRef.current) return;
    const assignedId = lead.assigned_to_salesperson_id;
    const originalAssignedId = originalLead.assigned_to_salesperson_id;
    const assignmentChanged = String(assignedId ?? "") !== String(originalAssignedId ?? "");
    if (assignmentChanged && assignedId == null) {
      setError("Select an active salesperson before saving the reassignment.");
      return;
    }
    savingRef.current = true;
    setIsSaving(true);
    setError("");
    setSaved("");
    let leadWasSaved = false;
    const token = sessionStorage.getItem("access_token");
    const draft = { ...lead };
    try {
      const leadResponse = await fetch(`${apiUrl}/admin/leads/${leadId}/details`, {
        method: "PATCH",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({
          name: draft.name || null,
          company: draft.company || null,
          email: draft.email || null,
          phone: draft.phone || null,
          market_source_id: draft.market_source_id ? Number(draft.market_source_id) : null,
          campaign_id: draft.campaign_id || null,
          location: draft.location || null,
          priority_id: draft.priority_id ? Number(draft.priority_id) : null,
        }),
      });
      if (!leadResponse.ok) {
        const body = await leadResponse.json().catch(() => ({}));
        throw new Error(body.detail || "Lead information could not be saved.");
      }
      leadWasSaved = true;

      if (assignmentChanged) {
        const assignmentResponse = await fetch(`${apiUrl}/admin/leads/${leadId}/assignment`, {
          method: "PATCH",
          headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
          body: JSON.stringify({ salesperson_id: Number(assignedId) }),
        });
        if (!assignmentResponse.ok) {
          const body = await assignmentResponse.json().catch(() => ({}));
          throw new Error(body.detail || "Salesperson reassignment could not be saved.");
        }
      }

      const assignedPerson = salesPersons.find((person) => person.user_id === Number(assignedId));
      const savedLead = {
        ...draft,
        assigned_to_name: assignmentChanged
          ? assignedPerson
            ? `${assignedPerson.first_name} ${assignedPerson.last_name || ""}`.trim()
            : null
          : draft.assigned_to_name,
      };
      setLead(savedLead);
      setOriginalLead(savedLead);
      setSaved("Changes saved successfully.");
    } catch (saveError) {
      const message = saveError instanceof Error ? saveError.message : "Changes could not be saved.";
      setError(leadWasSaved
        ? `Lead information was saved, but salesperson reassignment failed: ${message}`
        : message);
      if (leadWasSaved) {
        const savedWithoutAssignment = {
          ...draft,
          assigned_to_salesperson_id: originalAssignedId,
          assigned_to_name: originalLead.assigned_to_name,
        };
        setLead(savedWithoutAssignment);
        setOriginalLead(savedWithoutAssignment);
      }
    } finally {
      savingRef.current = false;
      setIsSaving(false);
    }
  }

  function cancelSettings() {
    if (!originalLead || isSaving) return;
    setLead({ ...originalLead });
    setError("");
    setSaved("");
  }

  async function saveFollowupChanges(
    followId: number,
    changes: Record<string, unknown>,
  ): Promise<FollowUp> {
    const token = sessionStorage.getItem("access_token");
    const response = await fetch(`${apiUrl}/admin/leads/${leadId}/follow-ups/${followId}`, {
      method: "PATCH",
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify(changes),
    });
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(body.detail || "Follow-up could not be saved.");
    }
    return response.json();
  }

  async function updateFollowupCompletion(followId: number, completed: boolean) {
    if (followupSavingRef.current) return;
    followupSavingRef.current = true;
    setIsSavingFollowup(true);
    setError("");
    setSaved("");
    try {
      const updated = await saveFollowupChanges(followId, { completed });
      setFollowups((current) => current.map((item) => item.follow_id === followId ? updated : item));
      setSaved("Follow-up updated successfully.");
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "Follow-up could not be saved.");
    } finally {
      followupSavingRef.current = false;
      setIsSavingFollowup(false);
    }
  }

  function openFollowupEditor(item: FollowUp) {
    setEditingFollowup(item);
    setEditFollowupForm(followupToDraft(item));
    setEditFollowupError("");
    setError("");
    setSaved("");
  }

  function cancelFollowupEdit() {
    if (isSavingFollowup) return;
    setEditingFollowup(null);
    setEditFollowupForm(null);
    setEditFollowupError("");
  }

  async function submitFollowupEdit(event: React.FormEvent) {
    event.preventDefault();
    if (!editingFollowup || !editFollowupForm || followupSavingRef.current) return;
    const title = editFollowupForm.title.trim();
    if (!title) {
      setEditFollowupError("Enter a follow-up type or title.");
      return;
    }
    if (!editFollowupForm.scheduled_date || !editFollowupForm.scheduled_time) {
      setEditFollowupError("Choose both a scheduled date and time.");
      return;
    }
    const originalDraft = followupToDraft(editingFollowup);
    const scheduledChanged =
      editFollowupForm.scheduled_date !== originalDraft.scheduled_date ||
      editFollowupForm.scheduled_time !== originalDraft.scheduled_time;
    let scheduledAt: string | undefined;
    if (scheduledChanged) {
      try {
        scheduledAt = datetimeLocalToUtcIso(
          `${editFollowupForm.scheduled_date}T${editFollowupForm.scheduled_time}`,
        );
      } catch {
        setEditFollowupError("Enter a valid scheduled date and time.");
        return;
      }
    }

    followupSavingRef.current = true;
    setIsSavingFollowup(true);
    setEditFollowupError("");
    setError("");
    setSaved("");
    try {
      const updated = await saveFollowupChanges(editingFollowup.follow_id, {
        title,
        ...(scheduledAt ? { scheduled_at: scheduledAt } : {}),
        points_to_discuss: editFollowupForm.points_to_discuss,
        summary_of_discussion: editFollowupForm.summary_of_discussion,
        completed: editFollowupForm.completed,
      });
      setFollowups((current) => current.map((item) => (
        item.follow_id === editingFollowup.follow_id ? updated : item
      )));
      setEditingFollowup(null);
      setEditFollowupForm(null);
      setSaved("Follow-up updated successfully.");
    } catch (saveError) {
      setEditFollowupError(
        saveError instanceof Error ? saveError.message : "Follow-up could not be saved.",
      );
    } finally {
      followupSavingRef.current = false;
      setIsSavingFollowup(false);
    }
  }

  async function submitFollowup(event: React.FormEvent) {
    event.preventDefault();
    const token = sessionStorage.getItem("access_token");
    const response = await fetch(`${apiUrl}/admin/leads/${leadId}/follow-ups`, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify({
        ...form,
        scheduled_at: datetimeLocalToUtcIso(form.scheduled_at),
      }),
    });
    if (!response.ok) {
      setError("Follow-up could not be created");
      return;
    }
    const created = await response.json();
    setFollowups((current) => [created, ...current]);
    setForm({ title: "", scheduled_at: "", points_to_discuss: "", summary_of_discussion: "" });
    setAddOpen(false);
  }

  if (!lead) return <main className="lead-detail-state">{error || "Loading lead details..."}</main>;

  return (
    <main className="lead-detail-page">
      <button className="lead-detail-back" type="button" onClick={() => router.push("/admin/leads")}>← Back to Leads</button>
      <header className="lead-detail-header">
        <p className="lead-detail-kicker">Lead Details</p>
        <div className="lead-detail-title">
          <h1>{lead.name || "Unnamed lead"}</h1>
          <CallLeadAction phone={lead.phone} leadName={lead.name} />
        </div>
      </header>
      <div className="lead-detail-tabs" role="tablist" aria-label="Lead details">
        {["summary", "follow-ups", "settings"].map((item) => (
          <button
            key={item}
            type="button"
            role="tab"
            aria-selected={tab === item}
            className={tab === item ? "active" : ""}
            onClick={() => setTab(item)}
          >
            {item === "follow-ups" ? "Follow-ups" : item[0].toUpperCase() + item.slice(1)}
          </button>
        ))}
      </div>
      {error && <p className="lead-detail-error" role="alert">{error}</p>}
      {saved && <p className="lead-detail-success" role="status">{saved}</p>}

      {tab === "summary" && (
        <section className="lead-summary-grid">
          {[
            ["Name", lead.name],
            ["Company", lead.company],
            ["Email", lead.email],
            ["Phone", lead.phone],
            ["Source", lead.source],
            ["Location", lead.location],
            ["Priority", lead.priority],
            ["Assigned To", lead.assigned_to_name],
            ["Created At", lead.created_at ? formatDate(String(lead.created_at), isStandardizedTimestamp(lead.timestamp_metadata, "created_at")) : null],
            ["Updated At", lead.updated_at ? formatDate(String(lead.updated_at), isStandardizedTimestamp(lead.timestamp_metadata, "updated_at")) : null],
            ["AI Lead Score", lead.ai_lead_score == null ? null : `${lead.ai_lead_score}/100`],
            ["Classification", lead.ai_lead_classification],
          ].map(([label, value]) => (
            <div className="lead-summary-field" key={String(label)}>
              <span>{label}</span>
              <strong>{value ? String(value) : "-"}</strong>
            </div>
          ))}
        </section>
      )}

      {tab === "follow-ups" && (
        <section className="lead-followups">
          <div className="lead-section-heading">
            <h2>Follow-ups</h2>
            <button type="button" className="submit-button" onClick={() => setAddOpen(true)}>Add Follow-up</button>
          </div>
          {addOpen && (
            <form className="lead-followup-form" onSubmit={submitFollowup}>
              <label>Follow-up Type / Title<input value={form.title} onChange={(event) => setForm({ ...form, title: event.target.value })} required /></label>
              <label>Scheduled Date and Time<input type="datetime-local" value={form.scheduled_at} onChange={(event) => setForm({ ...form, scheduled_at: event.target.value })} required /></label>
              <label>Points to Discuss<textarea value={form.points_to_discuss} onChange={(event) => setForm({ ...form, points_to_discuss: event.target.value })} /></label>
              <label>Summary of Discussion<textarea value={form.summary_of_discussion} onChange={(event) => setForm({ ...form, summary_of_discussion: event.target.value })} /></label>
              <div className="lead-followup-actions">
                <button type="button" className="modal-cancel" onClick={() => setAddOpen(false)}>Cancel</button>
                <button type="submit" className="submit-button">Save Follow-up</button>
              </div>
            </form>
          )}
          {followups.map((item) => (
            <article className="lead-followup-card" key={item.follow_id}>
              <div className="lead-followup-title">
                <div><h3>{item.title}</h3><time>{formatDate(item.scheduled_at, isStandardizedTimestamp(item.timestamp_metadata, "scheduled_at"))}</time></div>
                <span className={`lead-followup-status ${item.status.toLowerCase()}`}>{item.status}</span>
              </div>
              <dl>
                <div><dt>Points to Discuss</dt><dd>{item.points_to_discuss || "-"}</dd></div>
                <div><dt>Summary of Discussion</dt><dd>{item.summary_of_discussion || "-"}</dd></div>
              </dl>
              <div className="lead-followup-actions">
                <label className="lead-complete-check">
                  <input
                    type="checkbox"
                    checked={item.completed}
                    disabled={isSavingFollowup}
                    onChange={(event) => void updateFollowupCompletion(
                      item.follow_id,
                      event.target.checked,
                    )}
                  />
                  Completed
                </label>
                <button
                  type="button"
                  className="lead-edit-followup"
                  disabled={isSavingFollowup}
                  onClick={() => openFollowupEditor(item)}
                >
                  Edit
                </button>
              </div>
            </article>
          ))}
        </section>
      )}

      {editingFollowup && editFollowupForm && (
        <div
          className="modal-backdrop"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget && !isSavingFollowup) {
              cancelFollowupEdit();
            }
          }}
        >
          <form
            className="edit-modal lead-followup-edit-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="lead-followup-edit-title"
            onSubmit={submitFollowupEdit}
            onKeyDown={(event) => {
              if (event.key === "Escape" && !isSavingFollowup) {
                event.preventDefault();
                cancelFollowupEdit();
              }
            }}
          >
            <div className="modal-heading">
              <div>
                <p className="eyebrow">Follow-up details</p>
                <h2 id="lead-followup-edit-title">Edit Follow-up</h2>
              </div>
            </div>
            <div className="edit-grid lead-followup-edit-grid">
              <label>
                Follow-up Type / Title
                <input
                  autoFocus
                  disabled={isSavingFollowup}
                  value={editFollowupForm.title}
                  onChange={(event) => setEditFollowupForm({
                    ...editFollowupForm,
                    title: event.target.value,
                  })}
                  maxLength={255}
                  required
                />
              </label>
              <label>
                Scheduled Date
                <input
                  type="date"
                  disabled={isSavingFollowup}
                  value={editFollowupForm.scheduled_date}
                  onChange={(event) => setEditFollowupForm({
                    ...editFollowupForm,
                    scheduled_date: event.target.value,
                  })}
                  required
                />
              </label>
              <label>
                Scheduled Time
                <input
                  type="time"
                  disabled={isSavingFollowup}
                  value={editFollowupForm.scheduled_time}
                  onChange={(event) => setEditFollowupForm({
                    ...editFollowupForm,
                    scheduled_time: event.target.value,
                  })}
                  required
                />
              </label>
              <label>
                Points to Discuss
                <textarea
                  disabled={isSavingFollowup}
                  value={editFollowupForm.points_to_discuss}
                  onChange={(event) => setEditFollowupForm({
                    ...editFollowupForm,
                    points_to_discuss: event.target.value,
                  })}
                  maxLength={10000}
                />
              </label>
              <label>
                Summary of Discussion
                <textarea
                  disabled={isSavingFollowup}
                  value={editFollowupForm.summary_of_discussion}
                  onChange={(event) => setEditFollowupForm({
                    ...editFollowupForm,
                    summary_of_discussion: event.target.value,
                  })}
                  maxLength={10000}
                />
              </label>
            </div>
            <label className="lead-complete-check lead-followup-edit-completed">
              <input
                type="checkbox"
                checked={editFollowupForm.completed}
                disabled={isSavingFollowup}
                onChange={(event) => setEditFollowupForm({
                  ...editFollowupForm,
                  completed: event.target.checked,
                })}
              />
              Completed
            </label>
            {editFollowupError && (
              <p className="lead-detail-error" role="alert">{editFollowupError}</p>
            )}
            <div className="modal-actions lead-followup-modal-actions">
              <button
                className="modal-cancel"
                type="button"
                disabled={isSavingFollowup}
                onClick={cancelFollowupEdit}
              >
                Cancel
              </button>
              <button className="submit-button" type="submit" disabled={isSavingFollowup}>
                {isSavingFollowup ? "Saving..." : "Save Changes"}
              </button>
            </div>
          </form>
        </div>
      )}

      {tab === "settings" && (
        <form className="lead-settings-form" onSubmit={saveSettings}>
          <div className="lead-settings-grid">
            {[
              ["name", "Name"],
              ["company", "Company"],
              ["email", "Email"],
              ["phone", "Phone"],
              ["campaign_id", "Campaign ID"],
              ["location", "Location"],
            ].map(([key, label]) => (
              <label key={key}>{label}<input disabled={isSaving} value={String(lead[key] ?? "")} onChange={(event) => setLead({ ...lead, [key]: event.target.value })} /></label>
            ))}
            <label>Source
              <select disabled={isSaving} value={String(lead.market_source_id ?? "")} onChange={(event) => setLead({ ...lead, market_source_id: event.target.value ? Number(event.target.value) : null })}>
                <option value="">No source</option>{sources.map((source) => <option key={source.market_source_id} value={source.market_source_id}>{source.name}</option>)}
              </select>
            </label>
            <label>Priority
              <select disabled={isSaving} value={String(lead.priority_id ?? "")} onChange={(event) => setLead({ ...lead, priority_id: event.target.value ? Number(event.target.value) : null })}>
                <option value="">No priority</option>{priorities.map((priority) => <option key={priority.priority_id} value={priority.priority_id}>{priority.name}</option>)}
              </select>
            </label>
            <label>Reassign Salesperson
              <select disabled={isSaving} value={String(lead.assigned_to_salesperson_id ?? "")} onChange={(event) => setLead({ ...lead, assigned_to_salesperson_id: event.target.value ? Number(event.target.value) : null })}>
                {lead.assigned_to_salesperson_id == null && <option value="" disabled>Unassigned</option>}
                {lead.assigned_to_salesperson_id != null && !salesPersons.some((person) => person.user_id === Number(lead.assigned_to_salesperson_id)) && (
                  <option value={String(lead.assigned_to_salesperson_id)} disabled>{String(lead.assigned_to_name || "Current salesperson")} (Inactive)</option>
                )}
                {salesPersons.map((person) => <option key={person.user_id} value={person.user_id}>{person.first_name} {person.last_name || ""}</option>)}
              </select>
            </label>
          </div>
          <div className="lead-settings-actions">
            <button type="button" className="modal-cancel" disabled={isSaving} onClick={cancelSettings}>Cancel</button>
            <button type="submit" className="submit-button" disabled={isSaving}>{isSaving ? "Saving..." : "Save Changes"}</button>
          </div>
        </form>
      )}
    </main>
  );
}
