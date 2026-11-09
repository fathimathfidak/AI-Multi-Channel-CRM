"use client";

import { useState } from "react";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";

type ConsentCampaign = {
  campaign_id: number;
  campaign_key: string;
  purpose: string;
};

type Props = {
  leadId: number;
};

export default function WhatsAppConsentRequest({ leadId }: Props) {
  const [isOpen, setIsOpen] = useState(false);
  const [campaigns, setCampaigns] = useState<ConsentCampaign[] | null>(null);
  const [selectedCampaignId, setSelectedCampaignId] = useState("");
  const [consentUrl, setConsentUrl] = useState("");
  const [error, setError] = useState("");
  const [isLoading, setIsLoading] = useState(false);

  async function openRequestForm() {
    setIsOpen((current) => !current);
    if (isOpen || campaigns !== null) return;
    setIsLoading(true);
    setError("");
    try {
      const token = sessionStorage.getItem("access_token");
      const response = await fetch(
        `${apiUrl}/whatsapp-consent/leads/${leadId}/eligible-campaigns`,
        {
          headers: { Authorization: `Bearer ${token}` },
          cache: "no-store",
        },
      );
      if (!response.ok) throw new Error();
      const result = (await response.json()) as {
        campaigns: ConsentCampaign[];
      };
      setCampaigns(result.campaigns);
    } catch {
      setError("Campaigns could not be loaded. Please try again.");
    } finally {
      setIsLoading(false);
    }
  }

  async function createRequest() {
    if (!selectedCampaignId || isLoading) return;
    setIsLoading(true);
    setError("");
    setConsentUrl("");
    try {
      const token = sessionStorage.getItem("access_token");
      const response = await fetch(
        `${apiUrl}/whatsapp-consent/campaigns/${selectedCampaignId}/requests`,
        {
          method: "POST",
          headers: {
            Authorization: `Bearer ${token}`,
            "Content-Type": "application/json",
          },
          body: JSON.stringify({ lead_id: leadId }),
        },
      );
      if (!response.ok) throw new Error();
      const result = (await response.json()) as { consent_url: string };
      setConsentUrl(result.consent_url);
    } catch {
      setError("Consent link could not be created. Please try again.");
    } finally {
      setIsLoading(false);
    }
  }

  async function copyConsentUrl() {
    try {
      await navigator.clipboard.writeText(consentUrl);
      setError("");
    } catch {
      setError("Link could not be copied. Select and copy the link manually.");
    }
  }

  return (
    <div className="whatsapp-consent-request">
      <button
        className="table-action"
        type="button"
        aria-expanded={isOpen}
        onClick={openRequestForm}
      >
        {isOpen ? "Close consent request" : "Request WhatsApp consent"}
      </button>
      {isOpen && (
        <div className="whatsapp-consent-request-panel">
          {isLoading && <p role="status">Loading...</p>}
          {campaigns?.length === 0 && (
            <p>No approved campaign is ready for consent requests.</p>
          )}
          {campaigns && campaigns.length > 0 && (
            <>
              <label>
                Approved campaign
                <select
                  value={selectedCampaignId}
                  onChange={(event) => setSelectedCampaignId(event.target.value)}
                >
                  <option value="">Choose a campaign</option>
                  {campaigns.map((campaign) => (
                    <option
                      key={campaign.campaign_id}
                      value={campaign.campaign_id}
                    >
                      {campaign.purpose} ({campaign.campaign_key})
                    </option>
                  ))}
                </select>
              </label>
              <button
                className="table-action"
                type="button"
                disabled={!selectedCampaignId || isLoading}
                onClick={createRequest}
              >
                Generate copyable link
              </button>
            </>
          )}
          {consentUrl && (
            <>
              <label>
                One-time link
                <input readOnly value={consentUrl} onFocus={(event) => event.currentTarget.select()} />
              </label>
              <button
                className="table-action"
                type="button"
                onClick={copyConsentUrl}
              >
                Copy link
              </button>
              <p>
                Send this link manually through the CRM message composer. It
                expires after 24 hours and is not sent automatically.
              </p>
            </>
          )}
          {error && <p role="alert">{error}</p>}
        </div>
      )}
    </div>
  );
}
