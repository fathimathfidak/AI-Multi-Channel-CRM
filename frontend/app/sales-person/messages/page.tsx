"use client";

import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";
const pageSize = 50;

type Lead = {
  lead_id: number;
  name: string | null;
  company: string | null;
  email: string | null;
  phone: string | null;
};

type LeadsResponse = {
  leads: Lead[];
  total_pages: number;
};

type LeadMessage = {
  message: string;
  message_datetime: string;
  is_outgoing: boolean;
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

export default function SalesPersonMessages() {
  const [leads, setLeads] = useState<Lead[] | null>(null);
  const [leadsError, setLeadsError] = useState("");
  const [selectedLeadId, setSelectedLeadId] = useState<number | null>(null);
  const [messages, setMessages] = useState<LeadMessage[] | null>(null);
  const [messagesError, setMessagesError] = useState("");
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState("");
  const selectedLeadIdRef = useRef<number | null>(null);
  const selectedLead = leads?.find((lead) => lead.lead_id === selectedLeadId);

  const sendMessage = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const message = draft.trim();
    if (!selectedLead || !message || sending) return;

    const sendingLeadId = selectedLead.lead_id;
    setSending(true);
    setSendError("");
    try {
      const response = await fetch(
        `${apiUrl}/staff/sales-person/leads/${sendingLeadId}/messages`,
        {
          method: "POST",
          headers: {
            Authorization: `Bearer ${sessionStorage.getItem("access_token")}`,
            "Content-Type": "application/json",
          },
          body: JSON.stringify({ message }),
        },
      );
      if (!response.ok) throw new Error();
      const sentMessage = (await response.json()) as LeadMessage;
      if (selectedLeadIdRef.current === sendingLeadId) {
        setMessages((current) => [...(current ?? []), sentMessage]);
      }
      setDraft("");
    } catch {
      setSendError("Message could not be sent. Please try again.");
    } finally {
      setSending(false);
    }
  };

  useEffect(() => {
    let ignore = false;
    const loadLeads = async () => {
      try {
        const token = sessionStorage.getItem("access_token");
        const firstResponse = await fetch(
          `${apiUrl}/staff/sales-person/leads?page=1&page_size=${pageSize}`,
          { headers: { Authorization: `Bearer ${token}` } },
        );
        if (!firstResponse.ok) throw new Error();
        const firstPage = (await firstResponse.json()) as LeadsResponse;
        const assignedLeads = [...firstPage.leads];

        for (let page = 2; page <= firstPage.total_pages; page += 1) {
          const response = await fetch(
            `${apiUrl}/staff/sales-person/leads?page=${page}&page_size=${pageSize}`,
            { headers: { Authorization: `Bearer ${token}` } },
          );
          if (!response.ok) throw new Error();
          const data = (await response.json()) as LeadsResponse;
          assignedLeads.push(...data.leads);
        }
        if (!ignore) setLeads(assignedLeads);
      } catch {
        if (!ignore) setLeadsError("Your assigned leads could not be loaded.");
      }
    };

    void loadLeads();
    return () => {
      ignore = true;
    };
  }, []);

  useEffect(() => {
    if (selectedLeadId === null) return;
    let ignore = false;
    setMessages(null);
    setMessagesError("");
    fetch(`${apiUrl}/staff/sales-person/leads/${selectedLeadId}/messages`, {
      headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` },
    })
      .then(async (response) => {
        if (!response.ok) throw new Error();
        const data = (await response.json()) as { messages: LeadMessage[] };
        if (!ignore) setMessages(data.messages);
      })
      .catch(() => {
        if (!ignore) setMessagesError("Messages for this lead could not be loaded.");
      });
    return () => {
      ignore = true;
    };
  }, [selectedLeadId]);

  return (
    <section className="staff-content staff-messages-page">
      <div className="staff-page-heading">
        <span className="staff-kicker">Sales communication</span>
        <h2>Messages</h2>
        <p>Conversations for your assigned leads.</p>
      </div>

      <div className="staff-messages-layout">
        <section className="staff-conversation-panel" aria-label="Conversations">
          <div className="staff-messages-panel-heading">Assigned Leads</div>
          {leads === null && !leadsError && (
            <div className="staff-conversation-empty">Loading assigned leads...</div>
          )}
          {leadsError && <div className="staff-conversation-empty" role="alert">{leadsError}</div>}
          {leads?.length === 0 && (
            <div className="staff-conversation-empty">No active leads assigned.</div>
          )}
          {leads && leads.length > 0 && (
            <div className="staff-conversation-list">
              {leads.map((lead) => (
                <button
                  className={`staff-conversation-item${selectedLeadId === lead.lead_id ? " is-selected" : ""}`}
                  type="button"
                  key={lead.lead_id}
                  aria-pressed={selectedLeadId === lead.lead_id}
                  onClick={() => {
                    setMessages(null);
                    setMessagesError("");
                    setSendError("");
                    selectedLeadIdRef.current = lead.lead_id;
                    setSelectedLeadId(lead.lead_id);
                  }}
                >
                  <span className="staff-conversation-avatar" aria-hidden="true">
                    {(lead.name || "U").charAt(0).toUpperCase()}
                  </span>
                  <span className="staff-conversation-copy">
                    <span className="staff-conversation-name">{lead.name || "Unnamed lead"}</span>
                    <span className="staff-conversation-detail">{lead.company || lead.phone || lead.email || `Lead #${lead.lead_id}`}</span>
                  </span>
                </button>
              ))}
            </div>
          )}
        </section>

        <section className="staff-chat-panel" aria-label="Conversation">
          {selectedLead ? (
            <>
              <div className="staff-chat-heading">
                <span className="staff-chat-avatar" aria-hidden="true">
                  {(selectedLead.name || "U").charAt(0).toUpperCase()}
                </span>
                <span className="staff-chat-identity">
                  <strong>{selectedLead.name || "Unnamed lead"}</strong>
                  <span>{selectedLead.phone || "Phone unavailable"}</span>
                </span>
              </div>
              {messages === null && !messagesError ? (
                <div className="staff-chat-empty">Loading messages...</div>
              ) : messagesError ? (
                <div className="staff-chat-empty" role="alert">{messagesError}</div>
              ) : messages?.length === 0 ? (
                <div className="staff-chat-empty staff-no-messages">
                  <span className="staff-message-empty-icon" aria-hidden="true">
                    <svg viewBox="0 0 24 24">
                      <path d="M5 6.5h14v10H9l-4 3v-13Z" />
                      <path d="M8.5 10.5h7M8.5 13.5h4" />
                    </svg>
                  </span>
                  <strong>No messages yet</strong>
                  <span>There are no messages for this lead.</span>
                </div>
              ) : (
                <div className="staff-message-list" aria-live="polite">
                  {messages?.map((item, index) => (
                    <article
                      className={`staff-message-entry${item.is_outgoing ? " is-outgoing" : ""}`}
                      key={`${item.message_datetime}-${index}`}
                    >
                      <p>{item.message}</p>
                      <time dateTime={item.message_datetime}>{formatDate(item.message_datetime)}</time>
                    </article>
                  ))}
                </div>
              )}
            </>
          ) : (
            <div className="staff-chat-empty">
              <span className="staff-message-empty-icon" aria-hidden="true">
                <svg viewBox="0 0 24 24">
                  <path d="M5 6.5h14v10H9l-4 3v-13Z" />
                  <path d="M8.5 10.5h7M8.5 13.5h4" />
                </svg>
              </span>
              <span>Select a lead to view its messages.</span>
            </div>
          )}
          <form className="staff-chat-composer" onSubmit={sendMessage}>
            <input
              type="text"
              aria-label="Message"
              placeholder="Write a message"
              value={draft}
              maxLength={4096}
              disabled={!selectedLead || sending}
              onChange={(event) => setDraft(event.target.value)}
            />
            <button type="submit" disabled={!selectedLead || !draft.trim() || sending}>
              {sending ? "Sending..." : "Send"}
            </button>
          </form>
          {sendError && <p className="staff-chat-send-error" role="alert">{sendError}</p>}
        </section>
      </div>
    </section>
  );
}
