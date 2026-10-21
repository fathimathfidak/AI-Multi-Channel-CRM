"use client";

import { ChangeEvent, useState } from "react";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";
const requiredLeadFields = ["lead_id", "full_name", "email", "phone"] as const;

type LeadImport = Record<(typeof requiredLeadFields)[number], string>;

type FailedLead = {
  leadId: string;
  message: string;
};

function isLeadImport(value: unknown): value is LeadImport {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const lead = value as Record<string, unknown>;
  return requiredLeadFields.every(
    (field) => typeof lead[field] === "string" && lead[field].trim().length > 0,
  );
}

function getErrorMessage(body: unknown, fallback: string) {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail?: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) return detail.map(String).join(", ");
  }
  return fallback;
}

export default function WhatsAppLeadImport() {
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [isImporting, setIsImporting] = useState(false);
  const [successMessage, setSuccessMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");
  const [failedLeads, setFailedLeads] = useState<FailedLead[]>([]);

  function selectFile(event: ChangeEvent<HTMLInputElement>) {
    setSelectedFile(event.target.files?.[0] ?? null);
    setSuccessMessage("");
    setErrorMessage("");
    setFailedLeads([]);
  }

  async function importLeads() {
    if (!selectedFile) {
      setErrorMessage("Select a JSON file to import.");
      return;
    }
    setIsImporting(true);
    setSuccessMessage("");
    setErrorMessage("");
    setFailedLeads([]);
    try {
      let payload: unknown;
      try {
        payload = JSON.parse(await selectedFile.text());
      } catch {
        throw new Error("The selected file contains invalid JSON.");
      }

      if (!Array.isArray(payload)) {
        throw new Error("The selected JSON file must contain an array of leads.");
      }

      const invalidLead = payload.findIndex((lead) => !isLeadImport(lead));
      if (invalidLead !== -1) {
        throw new Error(`Lead ${invalidLead + 1} is missing a required field.`);
      }

      let imported = 0;
      let duplicates = 0;
      const failures: FailedLead[] = [];
      const accessToken = sessionStorage.getItem("access_token");

      for (const lead of payload) {
        try {
          const response = await fetch(`${apiUrl}/admin/whatsapp/import`, {
            method: "POST",
            headers: {
              Authorization: `Bearer ${accessToken}`,
              "Content-Type": "application/json",
            },
            body: JSON.stringify(lead),
          });
          const body = await response.json().catch(() => ({}));
          if (!response.ok) {
            throw new Error(getErrorMessage(body, "Unable to import the lead."));
          }
          if (body.status === "duplicate") {
            duplicates += 1;
          } else {
            imported += 1;
          }
        } catch (error) {
          failures.push({
            leadId: lead.lead_id,
            message: error instanceof Error ? error.message : "Unable to import the lead.",
          });
        }
      }

      setFailedLeads(failures);
      setSuccessMessage(
        `Import completed\n\nTotal: ${payload.length}\nImported: ${imported}\nDuplicates: ${duplicates}\nFailed: ${failures.length}`,
      );
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "Unable to import the lead.");
    } finally {
      setIsImporting(false);
    }
  }

  return (
    <section className="dashboard-content whatsapp-import-page">
      <p className="eyebrow">Admin workspace</p>
      <h1>WhatsApp Lead Import</h1>
      <p className="intro">Import a mock WhatsApp lead response into the CRM.</p>
      <div className="edit-modal whatsapp-import-form">
        <label className="whatsapp-file-label" htmlFor="whatsapp-lead-file">
          JSON file
          <input id="whatsapp-lead-file" type="file" accept=".json,application/json" onChange={selectFile} />
        </label>
        {selectedFile && <p className="whatsapp-selected-file">Selected: {selectedFile.name}</p>}
        {errorMessage && <p className="form-error" role="alert">{errorMessage}</p>}
        {successMessage && <p className="success-message" role="status" style={{ whiteSpace: "pre-line" }}>{successMessage}</p>}
        {failedLeads.length > 0 && (
          <ul className="form-error" role="alert">
            {failedLeads.map((failure) => (
              <li key={failure.leadId}>{failure.leadId}: {failure.message}</li>
            ))}
          </ul>
        )}
        <button className="submit-button" type="button" onClick={importLeads} disabled={isImporting}>
          {isImporting ? "Importing..." : "Import"}
        </button>
      </div>
    </section>
  );
}