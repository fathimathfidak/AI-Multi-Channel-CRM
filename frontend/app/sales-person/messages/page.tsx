"use client";

import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { useSearchParams } from "next/navigation";
import WhatsAppConsentRequest from "../../components/WhatsAppConsentRequest";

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

type WhatsAppConversation = {
  connection_id: number | null;
  display_phone_number: string | null;
  label: string;
  latest_message_at: string | null;
};

type LeadMessage = {
  message: string;
  message_datetime: string;
  is_outgoing: boolean;
  sender: "You" | "Lead";
};

type WhatsAppTemplateComponent = {
  type: string;
  format?: string;
  text?: string;
  buttons?: Array<{ type: string; url?: string; text?: string }>;
};

type WhatsAppTemplate = {
  name: string;
  language: string;
  category: string | null;
  components: WhatsAppTemplateComponent[];
};

type TemplateField = {
  key: string;
  label: string;
  componentType: "header" | "body" | "button";
  parameterType: "text" | "image" | "video" | "document" | "payload";
  count: number;
  subType?: "url" | "quick_reply";
  index?: string;
};

type MessageWindow = {
  has_verified_inbound: boolean;
  service_window_open: boolean;
  globally_opted_out: boolean;
};

function getTemplateFields(template: WhatsAppTemplate): TemplateField[] {
  const fields: TemplateField[] = [];
  template.components.forEach((component, componentIndex) => {
    const type = component.type.toUpperCase();
    if (type === "HEADER") {
      const format = (component.format || "TEXT").toUpperCase();
      if (format === "TEXT") {
        const count = component.text?.match(/\{\{\s*[^{}]+\s*\}\}/g)?.length ?? 0;
        if (count > 0) {
          fields.push({
            key: `header-${componentIndex}`,
            label: `Header text (${count} ${count === 1 ? "value" : "values"})`,
            componentType: "header",
            parameterType: "text",
            count,
          });
        }
      } else if (["IMAGE", "VIDEO", "DOCUMENT"].includes(format)) {
        fields.push({
          key: `header-${componentIndex}`,
          label: `Header ${format.toLowerCase()} URL or ID`,
          componentType: "header",
          parameterType: format.toLowerCase() as "image" | "video" | "document",
          count: 1,
        });
      }
    } else if (type === "BODY") {
      const count = component.text?.match(/\{\{\s*[^{}]+\s*\}\}/g)?.length ?? 0;
      if (count > 0) {
        fields.push({
          key: `body-${componentIndex}`,
          label: `Body text (${count} ${count === 1 ? "value" : "values"})`,
          componentType: "body",
          parameterType: "text",
          count,
        });
      }
    } else if (type === "BUTTONS") {
      component.buttons?.forEach((button, buttonIndex) => {
        const buttonType = button.type.toUpperCase();
        if (buttonType === "QUICK_REPLY") {
          fields.push({
            key: `button-${buttonIndex}-quick-reply`,
            label: `Quick reply button ${buttonIndex + 1} payload`,
            componentType: "button",
            parameterType: "payload",
            count: 1,
            subType: "quick_reply",
            index: String(buttonIndex),
          });
        } else if (buttonType === "URL") {
          const count = button.url?.match(/\{\{\s*[^{}]+\s*\}\}/g)?.length ?? 0;
          if (count > 0) {
            fields.push({
              key: `button-${buttonIndex}-url`,
              label: `URL button ${buttonIndex + 1} (${count} ${count === 1 ? "value" : "values"})`,
              componentType: "button",
              parameterType: "text",
              count,
              subType: "url",
              index: String(buttonIndex),
            });
          }
        }
      });
    }
  });
  return fields;
}

function buildTemplateComponents(
  fields: TemplateField[],
  values: Record<string, string>,
) {
  return fields.map((field) => {
    const valuesForField = Array.from(
      { length: field.count },
      (_, index) => values[`${field.key}-${index}`]?.trim() ?? "",
    );
    const parameters = valuesForField.map((value) =>
      field.parameterType === "text"
        ? { type: "text", text: value }
        : field.parameterType === "payload"
          ? { type: "payload", payload: value }
          : {
              type: field.parameterType,
              [field.parameterType]: /^https?:\/\//i.test(value)
                ? { link: value }
                : { id: value },
            },
    );
    return {
      type: field.componentType,
      ...(field.subType ? { sub_type: field.subType, index: field.index } : {}),
      parameters,
    };
  });
}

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
  const searchParams = useSearchParams();
  const requestedLeadId = searchParams.get("lead_id");
  const [leads, setLeads] = useState<Lead[] | null>(null);
  const [leadsError, setLeadsError] = useState("");
  const [selectedLeadId, setSelectedLeadId] = useState<number | null>(null);
  const [conversations, setConversations] = useState<WhatsAppConversation[] | null>(null);
  const [selectedConversationKey, setSelectedConversationKey] = useState<string | null>(null);
  const [messages, setMessages] = useState<LeadMessage[] | null>(null);
  const [messagesError, setMessagesError] = useState("");
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState("");
  const [messageWindow, setMessageWindow] = useState<MessageWindow | null>(null);
  const [messageWindowError, setMessageWindowError] = useState("");
  const [templates, setTemplates] = useState<WhatsAppTemplate[]>([]);
  const [templatesError, setTemplatesError] = useState("");
  const [selectedTemplateKey, setSelectedTemplateKey] = useState("");
  const [templateValues, setTemplateValues] = useState<Record<string, string>>({});
  const [sendMode, setSendMode] = useState<"text" | "template">("text");
  const selectedLeadIdRef = useRef<number | null>(null);
  const appliedRequestedLeadIdRef = useRef<string | null>(null);
  const selectedLead = leads?.find((lead) => lead.lead_id === selectedLeadId);
  const conversationQuery = (() => {
    if (
      selectedConversationKey === null
      || (selectedConversationKey === "legacy" && (conversations?.length ?? 0) <= 1)
    ) return "";
    return selectedConversationKey === "legacy"
      ? "?connection_id=0"
      : `?connection_id=${encodeURIComponent(selectedConversationKey)}`;
  })();
  const selectedConnectionId = selectedConversationKey === "legacy"
    ? ((conversations?.length ?? 0) > 1 ? 0 : null)
    : selectedConversationKey === null
      ? null
      : Number(selectedConversationKey);
  const selectedTemplate = templates.find(
    (template) => `${template.name}:${template.language}` === selectedTemplateKey,
  );
  const selectedTemplateFields = selectedTemplate
    ? getTemplateFields(selectedTemplate)
    : [];
  const templateValuesComplete = selectedTemplateFields.every((field) =>
    Array.from(
      { length: field.count },
      (_, index) => templateValues[`${field.key}-${index}`]?.trim(),
    ).every(Boolean),
  );
  const templateMessagingAllowed = Boolean(
    selectedTemplate
    && messageWindow?.has_verified_inbound
    && !messageWindow.globally_opted_out
    && templateValuesComplete,
  );

  const sendMessage = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const message = draft.trim();
    if (!selectedLead || sending) return;
    if (
      sendMode === "text"
      && (!message || !messageWindow?.service_window_open)
    ) return;
    if (
      sendMode === "template"
      && (
        !templateMessagingAllowed
      )
    ) return;

    const sendingLeadId = selectedLead.lead_id;
    const connectionPayload = selectedConnectionId === null
      ? {}
      : { connection_id: selectedConnectionId };
    setSending(true);
    setSendError("");
    try {
      const response = await fetch(
        `${apiUrl}/staff/sales-person/leads/${sendingLeadId}/messages${sendMode === "template" ? "/template" : ""}`,
        {
          method: "POST",
          headers: {
            Authorization: `Bearer ${sessionStorage.getItem("access_token")}`,
            "Content-Type": "application/json",
          },
          body: JSON.stringify(
            sendMode === "template" && selectedTemplate
              ? {
                  ...connectionPayload,
                  template_name: selectedTemplate.name,
                  template_language: selectedTemplate.language,
                  components: buildTemplateComponents(
                    selectedTemplateFields,
                    templateValues,
                  ),
                }
              : { message, ...connectionPayload },
          ),
        },
      );
      if (!response.ok) {
        const errorBody = (await response.json().catch(() => null)) as {
          detail?: unknown;
        } | null;
        throw new Error(
          typeof errorBody?.detail === "string"
            ? errorBody.detail
            : "Message could not be sent. Please try again.",
        );
      }
      const sentMessage = (await response.json()) as LeadMessage;
      if (selectedLeadIdRef.current === sendingLeadId) {
        setMessages((current) => [...(current ?? []), sentMessage]);
      }
      setDraft("");
      setTemplateValues({});
    } catch (error) {
      setSendError(
        error instanceof Error && error.message
          ? error.message
          : "Message could not be sent. Please try again.",
      );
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
    let ignore = false;
    let requestInFlight = false;

    const refreshRecentLeads = async () => {
      if (
        ignore
        || requestInFlight
        || document.visibilityState !== "visible"
      ) return;
      requestInFlight = true;
      try {
        const response = await fetch(
          `${apiUrl}/staff/sales-person/leads?page=1&page_size=${pageSize}`,
          {
            headers: {
              Authorization: `Bearer ${sessionStorage.getItem("access_token")}`,
            },
          },
        );
        if (!response.ok) throw new Error("Unable to refresh assigned leads");
        const data = (await response.json()) as LeadsResponse;
        if (!ignore) {
          const recentLeads = data.leads;
          const recentLeadIds = new Set(recentLeads.map((lead) => lead.lead_id));
          setLeads((current) => current
            ? [
                ...recentLeads,
                ...current.filter((lead) => !recentLeadIds.has(lead.lead_id)),
              ]
            : recentLeads);
          setLeadsError("");
        }
      } catch {
        if (!ignore) setLeadsError("Your assigned leads could not be refreshed.");
      } finally {
        requestInFlight = false;
      }
    };

    const refreshInterval = window.setInterval(() => {
      void refreshRecentLeads();
    }, 5000);
    const refreshOnFocus = () => void refreshRecentLeads();
    const refreshWhenVisible = () => {
      if (document.visibilityState === "visible") void refreshRecentLeads();
    };
    window.addEventListener("focus", refreshOnFocus);
    document.addEventListener("visibilitychange", refreshWhenVisible);

    return () => {
      ignore = true;
      window.clearInterval(refreshInterval);
      window.removeEventListener("focus", refreshOnFocus);
      document.removeEventListener("visibilitychange", refreshWhenVisible);
    };
  }, []);

  useEffect(() => {
    if (
      !leads
      || !requestedLeadId
      || appliedRequestedLeadIdRef.current === requestedLeadId
    ) return;
    const leadId = Number(requestedLeadId);
    if (!Number.isInteger(leadId) || !leads.some((lead) => lead.lead_id === leadId)) {
      return;
    }
    appliedRequestedLeadIdRef.current = requestedLeadId;
    selectedLeadIdRef.current = leadId;
    setSelectedLeadId(leadId);
  }, [leads, requestedLeadId]);

  useEffect(() => {
    if (selectedLeadId === null) return;
    let ignore = false;
    setConversations(null);
    setSelectedConversationKey(null);
    setMessages(null);
    setMessageWindow(null);
    const loadConversations = async () => {
      try {
        const response = await fetch(
          `${apiUrl}/staff/sales-person/leads/${selectedLeadId}/whatsapp-conversations`,
          {
            headers: {
              Authorization: `Bearer ${sessionStorage.getItem("access_token")}`,
            },
          },
        );
        if (!response.ok) throw new Error();
        const data = (await response.json()) as {
          conversations: WhatsAppConversation[];
        };
        if (!ignore) {
          setConversations(data.conversations);
          const firstConversation = data.conversations[0];
          setSelectedConversationKey(
            firstConversation
              ? firstConversation.connection_id === null
                ? "legacy"
                : String(firstConversation.connection_id)
              : null,
          );
        }
      } catch {
        if (!ignore) {
          setConversations([]);
          setSelectedConversationKey(null);
          setMessagesError("WhatsApp conversations could not be loaded.");
        }
      }
    };
    void loadConversations();
    return () => {
      ignore = true;
    };
  }, [selectedLeadId]);

  useEffect(() => {
    if (selectedLeadId === null || selectedConversationKey === null) return;
    let ignore = false;
    let hasLoadedMessages = false;
    let requestInFlight = false;
    setMessagesError("");
    const loadMessages = async () => {
      if (requestInFlight) return;
      requestInFlight = true;
      try {
        const response = await fetch(
          `${apiUrl}/staff/sales-person/leads/${selectedLeadId}/messages${conversationQuery}`,
          {
            headers: {
              Authorization: `Bearer ${sessionStorage.getItem("access_token")}`,
            },
          },
        );
        if (!response.ok) throw new Error();
        const data = (await response.json()) as { messages: LeadMessage[] };
        if (!ignore) {
          setMessages(data.messages);
          setMessagesError("");
          hasLoadedMessages = true;
        }
      } catch {
        if (!ignore) {
          if (!hasLoadedMessages) {
            setMessagesError("Messages for this lead could not be loaded.");
          }
        }
      } finally {
        requestInFlight = false;
      }
    };

    void loadMessages();
    const refreshInterval = window.setInterval(() => {
      if (document.visibilityState === "visible") void loadMessages();
    }, 5000);
    const refreshOnFocus = () => void loadMessages();
    window.addEventListener("focus", refreshOnFocus);
    return () => {
      ignore = true;
      window.clearInterval(refreshInterval);
      window.removeEventListener("focus", refreshOnFocus);
    };
  }, [selectedLeadId, selectedConversationKey, conversationQuery]);

  useEffect(() => {
    if (selectedLeadId === null || selectedConversationKey === null) return;
    let ignore = false;
    const token = sessionStorage.getItem("access_token");
    const headers = { Authorization: `Bearer ${token}` };

    const loadMessageWindow = async () => {
      try {
        const response = await fetch(
          `${apiUrl}/staff/sales-person/leads/${selectedLeadId}/message-window${conversationQuery}`,
          { headers },
        );
        if (!response.ok) throw new Error();
        const data = (await response.json()) as MessageWindow;
        if (!ignore) {
          setMessageWindow(data);
          setMessageWindowError("");
          setSendMode(data.service_window_open ? "text" : "template");
        }
      } catch {
        if (!ignore) {
          setMessageWindow(null);
          setMessageWindowError("Messaging availability could not be checked.");
        }
      }
    };

    const loadTemplates = async () => {
      try {
        const response = await fetch(
          `${apiUrl}/staff/sales-person/leads/${selectedLeadId}/whatsapp-templates${conversationQuery}`,
          { headers },
        );
        if (!response.ok) {
          const errorBody = (await response.json().catch(() => null)) as {
            detail?: unknown;
          } | null;
          throw new Error(
            typeof errorBody?.detail === "string"
              ? errorBody.detail
              : "Approved templates could not be loaded.",
          );
        }
        const data = (await response.json()) as {
          templates: WhatsAppTemplate[];
        };
        if (!ignore) {
          setTemplates(data.templates);
          setTemplatesError("");
          setSelectedTemplateKey((current) =>
            data.templates.some(
              (template) => `${template.name}:${template.language}` === current,
            )
              ? current
              : data.templates.length > 0
                ? `${data.templates[0].name}:${data.templates[0].language}`
                : "",
          );
        }
      } catch (error) {
        if (!ignore) {
          setTemplates([]);
          setSelectedTemplateKey("");
          setTemplatesError(
            error instanceof Error && error.message
              ? error.message
              : "Approved templates could not be loaded.",
          );
        }
      }
    };

    void loadMessageWindow();
    void loadTemplates();
    const refreshInterval = window.setInterval(() => {
      if (document.visibilityState === "visible") void loadMessageWindow();
    }, 30000);
    const refreshOnFocus = () => void loadMessageWindow();
    window.addEventListener("focus", refreshOnFocus);
    return () => {
      ignore = true;
      window.clearInterval(refreshInterval);
      window.removeEventListener("focus", refreshOnFocus);
    };
  }, [selectedLeadId, selectedConversationKey, conversationQuery]);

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
                    setConversations(null);
                    setSelectedConversationKey(null);
                    setMessagesError("");
                    setSendError("");
                    setMessageWindow(null);
                    setMessageWindowError("");
                    setTemplates([]);
                    setTemplatesError("");
                    setSelectedTemplateKey("");
                    setTemplateValues({});
                    setSendMode("text");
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
              {conversations && conversations.length > 1 && (
                <label className="staff-template-composer">
                  WhatsApp business number
                  <select
                    value={selectedConversationKey ?? ""}
                    disabled={sending}
                    onChange={(event) => {
                      setSelectedConversationKey(event.target.value);
                      setMessages(null);
                      setMessageWindow(null);
                      setTemplates([]);
                      setSendError("");
                    }}
                  >
                    {conversations.map((conversation) => (
                      <option
                        key={conversation.connection_id ?? "legacy"}
                        value={
                          conversation.connection_id === null
                            ? "legacy"
                            : String(conversation.connection_id)
                        }
                      >
                        {conversation.label}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <WhatsAppConsentRequest
                key={selectedLead.lead_id}
                leadId={selectedLead.lead_id}
              />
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
                      <span className="staff-message-sender">{item.sender}</span>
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
          {messageWindowError && (
            <p className="staff-chat-send-error" role="alert">{messageWindowError}</p>
          )}
          {messageWindow?.globally_opted_out && (
            <p className="staff-chat-send-error" role="alert">
              The customer has opted out of WhatsApp messages.
            </p>
          )}
          {messageWindow && !messageWindow.has_verified_inbound && (
            <p className="staff-chat-send-error" role="alert">
              A verified customer message is required before sending.
            </p>
          )}
          {sendMode === "template" && selectedLead && (
            <div className="staff-template-composer">
              {templates.length > 0 ? (
                <>
                  <label>
                    Approved WhatsApp template
                    <select
                      value={selectedTemplateKey}
                      disabled={sending}
                      onChange={(event) => {
                        setSelectedTemplateKey(event.target.value);
                        setTemplateValues({});
                      }}
                    >
                      {templates.map((template) => (
                        <option
                          key={`${template.name}:${template.language}`}
                          value={`${template.name}:${template.language}`}
                        >
                          {template.name} ({template.language})
                        </option>
                      ))}
                    </select>
                  </label>
                  {selectedTemplate?.components
                    .filter((component) => component.text)
                    .map((component, index) => (
                      <p className="staff-template-preview" key={`${component.type}-${index}`}>
                        {component.text}
                      </p>
                    ))}
                  {selectedTemplateFields.map((field) =>
                    Array.from({ length: field.count }, (_, index) => (
                      <label key={`${field.key}-${index}`}>
                        {field.label}{field.count > 1 ? ` ${index + 1}` : ""}
                        <input
                          type="text"
                          value={templateValues[`${field.key}-${index}`] ?? ""}
                          maxLength={1024}
                          disabled={sending}
                          onChange={(event) =>
                            setTemplateValues((current) => ({
                              ...current,
                              [`${field.key}-${index}`]: event.target.value,
                            }))
                          }
                        />
                      </label>
                    )),
                  )}
                  {selectedTemplate && selectedTemplateFields.length === 0 && (
                    <p className="staff-template-preview">
                      This template has no parameters.
                    </p>
                  )}
                </>
              ) : (
                <p className="staff-template-preview" role="status">
                  {templatesError || "No approved WhatsApp templates are available."}
                </p>
              )}
            </div>
          )}
          <form className="staff-chat-composer" onSubmit={sendMessage}>
            {sendMode === "text" && (
              <input
                type="text"
                aria-label="Message"
                placeholder="Write a message"
                value={draft}
                maxLength={4096}
                disabled={
                  !selectedLead
                  || sending
                  || !messageWindow?.service_window_open
                  || !messageWindow.has_verified_inbound
                  || messageWindow.globally_opted_out
                }
                onChange={(event) => setDraft(event.target.value)}
              />
            )}
            <button
              type="submit"
              disabled={
                !selectedLead
                || sending
                || (sendMode === "text" && (!draft.trim() || !messageWindow?.service_window_open))
                || (sendMode === "template" && !templateMessagingAllowed)
              }
            >
              {sending ? "Sending..." : "Send"}
            </button>
          </form>
          {sendError && <p className="staff-chat-send-error" role="alert">{sendError}</p>}
        </section>
      </div>
    </section>
  );
}
