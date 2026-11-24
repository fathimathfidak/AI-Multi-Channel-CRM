"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent } from "react";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";

type Role = "admin" | "sales-person";
type Lead = { lead_id: number; name: string | null; email: string };
type Recipient = { lead_id: number; email: string };
type EmailHistoryItem = {
  email_history_id: number;
  recipient_email: string;
  subject: string;
  sent_by: string;
  sent_at: string;
  status: "Sent" | "Failed";
  error_details: string | null;
};
type SendResult = {
  sent_count: number;
  failed_count: number;
  results: Array<{
    recipient_email: string;
    status: "Sent" | "Failed";
    error_details: string | null;
  }>;
};

function formatDate(value: string) {
  const timestamp = /(?:Z|[+-]\d{2}:\d{2})$/.test(value) ? value : `${value}Z`;
  return new Intl.DateTimeFormat("en-US", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
    timeZone: "Asia/Kolkata",
  }).format(new Date(timestamp));
}

function messageFromError(value: unknown, fallback: string) {
  return value instanceof Error ? value.message : fallback;
}

function responseError(response: Response, action: string) {
  if (response.status === 401) {
    return new Error(`${action} (HTTP 401). Your session may have expired.`);
  }
  if (response.status === 403) {
    return new Error(`${action} (HTTP 403). This account is not permitted to access this data.`);
  }
  if (response.status === 404) {
    return new Error(
      `${action} (HTTP 404). The running backend does not expose this Email API; restart it to load the updated routes.`,
    );
  }
  if (response.status >= 500) {
    return new Error(`${action} (HTTP ${response.status}). Check the backend logs.`);
  }
  return new Error(`${action} (HTTP ${response.status}).`);
}

export default function EmailModule({ role }: { role: Role }) {
  const [leads, setLeads] = useState<Lead[] | null>(null);
  const [selectedLeadIds, setSelectedLeadIds] = useState<Set<number>>(new Set());
  const [search, setSearch] = useState("");
  const [subject, setSubject] = useState("");
  const [description, setDescription] = useState("");
  const [history, setHistory] = useState<EmailHistoryItem[]>([]);
  const [historyPage, setHistoryPage] = useState(1);
  const [historyTotalPages, setHistoryTotalPages] = useState(0);
  const [loading, setLoading] = useState(true);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [pageError, setPageError] = useState("");
  const [historyError, setHistoryError] = useState("");
  const [providerWarning, setProviderWarning] = useState("");
  const [sending, setSending] = useState(false);
  const [sendResult, setSendResult] = useState<SendResult | null>(null);
  const [sendError, setSendError] = useState("");
  const sendInFlight = useRef(false);

  const recipients = useMemo(() => {
    const seen = new Set<string>();
    return (leads ?? []).reduce<Recipient[]>((result, lead) => {
      const email = lead.email.trim().toLowerCase();
      if (selectedLeadIds.has(lead.lead_id) && !seen.has(email)) {
        seen.add(email);
        result.push({ lead_id: lead.lead_id, email });
      }
      return result;
    }, []);
  }, [leads, selectedLeadIds]);

  const visibleLeads = useMemo(() => {
    const query = search.trim().toLowerCase();
    return (leads ?? []).filter((lead) => (
      !query
      || (lead.name ?? "").toLowerCase().includes(query)
      || lead.email.toLowerCase().includes(query)
    ));
  }, [leads, search]);

  const allVisibleSelected = visibleLeads.length > 0
    && visibleLeads.every((lead) => selectedLeadIds.has(lead.lead_id));

  async function refreshHistory(token: string, page = 1) {
    setHistoryLoading(true);
    try {
      const response = await fetch(`${apiUrl}/email/history?page=${page}&page_size=25`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!response.ok) throw responseError(response, "Email history could not be loaded");
      const result = await response.json();
      setHistory(result.history as EmailHistoryItem[]);
      setHistoryPage(result.current_page as number);
      setHistoryTotalPages(result.total_pages as number);
      setHistoryError("");
    } catch (error) {
      setHistoryError(messageFromError(error, "Email history could not be loaded."));
    } finally {
      setHistoryLoading(false);
    }
  }

  useEffect(() => {
    let active = true;
    const token = sessionStorage.getItem("access_token");
    if (!token) {
      setPageError("Your session has expired. Please sign in again.");
      setLoading(false);
      setHistoryLoading(false);
      return () => { active = false; };
    }

    fetch(`${apiUrl}/email/leads`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then(async (response) => {
        if (!response.ok) throw responseError(response, "Lead email addresses could not be loaded");
        const result = await response.json();
        if (active) {
          setLeads(result.leads as Lead[]);
          setPageError("");
        }
      })
      .catch((error: unknown) => {
        if (active) setPageError(messageFromError(error, "Lead email addresses could not be loaded."));
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    fetch(`${apiUrl}/email/status`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then(async (response) => {
        if (!response.ok) throw responseError(response, "Email delivery status could not be checked");
        const status = await response.json();
        if (active) {
          setProviderWarning(
            status.configured
              ? ""
              : `${status.message} Failed attempts will be recorded until SMTP is configured.`,
          );
        }
      })
      .catch((error: unknown) => {
        if (active) setProviderWarning(messageFromError(error, "Email delivery status could not be checked."));
      });

    void refreshHistory(token, 1);
    return () => { active = false; };
  }, []);

  function toggleLead(leadId: number, checked: boolean) {
    setSelectedLeadIds((current) => {
      const next = new Set(current);
      if (checked) next.add(leadId);
      else next.delete(leadId);
      return next;
    });
    setSendResult(null);
    setSendError("");
  }

  function toggleAllVisible(checked: boolean) {
    setSelectedLeadIds((current) => {
      const next = new Set(current);
      visibleLeads.forEach((lead) => {
        if (checked) next.add(lead.lead_id);
        else next.delete(lead.lead_id);
      });
      return next;
    });
    setSendResult(null);
    setSendError("");
  }

  function removeRecipient(email: string) {
    setSelectedLeadIds((current) => new Set(
      [...current].filter((leadId) => (
        leads?.find((lead) => lead.lead_id === leadId)?.email.trim().toLowerCase() !== email
      )),
    ));
  }

  async function sendEmail(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sendInFlight.current || sending) return;
    setSendError("");
    setSendResult(null);

    const cleanSubject = subject.trim();
    const cleanDescription = description.trim();
    if (recipients.length === 0) {
      setSendError("Select at least one lead with a valid email address.");
      return;
    }
    if (!cleanSubject || /[\r\n]/.test(cleanSubject)) {
      setSendError("Enter a subject on one line.");
      return;
    }
    if (!cleanDescription) {
      setSendError("Enter an email description.");
      return;
    }

    const token = sessionStorage.getItem("access_token");
    if (!token) {
      setSendError("Your session has expired. Please sign in again.");
      return;
    }

    sendInFlight.current = true;
    setSending(true);
    try {
      const response = await fetch(`${apiUrl}/email/send`, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${token}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          recipients,
          subject: cleanSubject,
          description: cleanDescription,
        }),
      });
      if (!response.ok) {
        throw responseError(response, "Email could not be sent");
      }
      const result = await response.json();
      setSendResult(result as SendResult);
      await refreshHistory(token, 1);
    } catch (error) {
      setSendError(messageFromError(error, "Email could not be sent."));
    } finally {
      sendInFlight.current = false;
      setSending(false);
    }
  }

  return (
    <section className="email-module">
      <header className="email-page-heading">
        <div>
          <span className="email-kicker">{role === "admin" ? "Admin workspace" : "Personal pipeline"}</span>
          <h1>Email</h1>
          <p>Select lead recipients, compose a message, and review email activity.</p>
        </div>
      </header>

      {pageError && <p className="email-feedback email-feedback-error" role="alert">{pageError}</p>}
      {providerWarning && (
        <p className="email-feedback email-feedback-error" role="status">{providerWarning}</p>
      )}

      <div className="email-workspace">
        <section className="email-card email-leads-card" aria-labelledby="email-leads-title">
          <div className="email-card-heading">
            <div>
              <h2 id="email-leads-title">Lead recipients</h2>
              <p>{role === "admin" ? "All leads with valid email addresses." : "Only leads actively assigned to you."}</p>
            </div>
            <span className="email-count">{recipients.length} selected</span>
          </div>
          <label className="email-search">
            <span>Search leads</span>
            <input
              type="search"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Search by name or email"
            />
          </label>
          {loading ? (
            <p className="email-empty" role="status">Loading lead email addresses...</p>
          ) : !pageError && visibleLeads.length === 0 ? (
            <p className="email-empty">{search ? "No leads match your search." : "No leads have valid email addresses yet."}</p>
          ) : visibleLeads.length > 0 ? (
            <div className="email-table-wrap">
              <table className="email-leads-table">
                <thead>
                  <tr>
                    <th>
                      <input
                        type="checkbox"
                        aria-label="Select all visible leads"
                        checked={allVisibleSelected}
                        onChange={(event) => toggleAllVisible(event.target.checked)}
                      />
                    </th>
                    <th>Lead name</th>
                    <th>Email address</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleLeads.map((lead) => (
                    <tr key={lead.lead_id}>
                      <td>
                        <input
                          type="checkbox"
                          aria-label={`Select ${lead.name || "lead"} (${lead.email})`}
                          checked={selectedLeadIds.has(lead.lead_id)}
                          onChange={(event) => toggleLead(lead.lead_id, event.target.checked)}
                        />
                      </td>
                      <td>{lead.name || "Unnamed lead"}</td>
                      <td>{lead.email}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </section>

        <form className="email-card email-compose" onSubmit={(event) => void sendEmail(event)}>
          <div className="email-card-heading">
            <div>
              <h2>Compose email</h2>
              <p>Each recipient receives a separate email.</p>
            </div>
          </div>
          <fieldset className="email-recipients">
            <legend>Recipients ({recipients.length})</legend>
            {recipients.length === 0 ? (
              <span className="email-recipient-placeholder">Select leads to add recipients.</span>
            ) : recipients.map((recipient) => (
              <span className="email-recipient-chip" key={recipient.email}>
                {recipient.email}
                <button
                  type="button"
                  aria-label={`Remove ${recipient.email}`}
                  onClick={() => removeRecipient(recipient.email)}
                >
                  ×
                </button>
              </span>
            ))}
          </fieldset>
          <label className="email-field">
            <span>Subject</span>
            <input
              type="text"
              required
              maxLength={998}
              value={subject}
              onChange={(event) => setSubject(event.target.value)}
              placeholder="Enter a subject"
            />
          </label>
          <label className="email-field">
            <span>Description</span>
            <textarea
              required
              maxLength={100000}
              rows={8}
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              placeholder="Write your email..."
            />
          </label>
          {sendError && <p className="email-feedback email-feedback-error" role="alert">{sendError}</p>}
          {sendResult && (
            <div
              className={`email-feedback ${sendResult.failed_count > 0 ? "email-feedback-error" : "email-feedback-success"}`}
              role={sendResult.failed_count > 0 ? "alert" : "status"}
            >
              SMTP accepted {sendResult.sent_count} message(s); {sendResult.failed_count} failed.
              {sendResult.results.some((item) => item.error_details) && (
                <ul>
                  {sendResult.results.filter((item) => item.error_details).map((item) => (
                    <li key={item.recipient_email}>{item.recipient_email}: {item.error_details}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
          <button className="email-send-button" type="submit" disabled={sending || recipients.length === 0}>
            {sending ? "Sending..." : "Send Email"}
          </button>
        </form>
      </div>

      <section className="email-card email-history-card" aria-labelledby="email-history-title">
        <div className="email-card-heading">
          <div>
            <h2 id="email-history-title">Email history</h2>
            <p>{role === "admin" ? "Email attempts across all users." : "Your email attempts."}</p>
          </div>
        </div>
        {historyLoading ? (
          <p className="email-empty" role="status">Loading email history...</p>
        ) : historyError ? (
          <p className="email-feedback email-feedback-error" role="alert">{historyError}</p>
        ) : history.length === 0 ? (
          <p className="email-empty">No email history yet.</p>
        ) : (
          <>
            <div className="email-table-wrap">
              <table className="email-history-table">
                <thead>
                  <tr>
                    <th>Recipient</th>
                    <th>Subject</th>
                    <th>Sent by</th>
                    <th>Sent date/time</th>
                    <th>Status</th>
                    <th>Error details</th>
                  </tr>
                </thead>
                <tbody>
                  {history.map((item) => (
                    <tr key={item.email_history_id}>
                      <td>{item.recipient_email}</td>
                      <td>{item.subject}</td>
                      <td>{item.sent_by || "Unknown"}</td>
                      <td><time dateTime={item.sent_at}>{formatDate(item.sent_at)}</time></td>
                      <td><span className={`email-status email-status-${item.status.toLowerCase()}`}>{item.status}</span></td>
                      <td>{item.error_details || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {historyTotalPages > 1 && (
              <div className="email-history-pagination">
                <span>Page {historyPage} of {historyTotalPages}</span>
                <div>
                  <button
                    type="button"
                    disabled={historyLoading || historyPage <= 1}
                    onClick={() => {
                      const token = sessionStorage.getItem("access_token");
                      if (token) void refreshHistory(token, historyPage - 1);
                    }}
                  >
                    Previous
                  </button>
                  <button
                    type="button"
                    disabled={historyLoading || historyPage >= historyTotalPages}
                    onClick={() => {
                      const token = sessionStorage.getItem("access_token");
                      if (token) void refreshHistory(token, historyPage + 1);
                    }}
                  >
                    Next
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </section>
    </section>
  );
}
