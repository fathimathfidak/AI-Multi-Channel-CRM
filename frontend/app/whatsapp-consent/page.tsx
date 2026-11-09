"use client";

import { useEffect, useState } from "react";
import type { FormEvent } from "react";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";

type ConsentPreview = {
  business_display_name: string;
  purpose: string;
  message_types: string;
  frequency_description: string;
  withdrawal_instructions: string;
  consent_text: string;
  consent_text_version: string;
  phone_confirmation_hint: string;
};

export default function WhatsAppConsentPage() {
  const [token, setToken] = useState("");
  const [preview, setPreview] = useState<ConsentPreview | null>(null);
  const [phoneNumber, setPhoneNumber] = useState("");
  const [affirmative, setAffirmative] = useState(false);
  const [error, setError] = useState("");
  const [decision, setDecision] = useState("");
  const [isLoading, setIsLoading] = useState(true);

  useEffect(() => {
    const fragment = new URLSearchParams(window.location.hash.slice(1));
    const linkToken = fragment.get("token") ?? "";
    window.history.replaceState(
      null,
      "",
      `${window.location.pathname}${window.location.search}`,
    );
    if (!linkToken) {
      setError("This consent link is invalid or has expired.");
      setIsLoading(false);
      return;
    }

    setToken(linkToken);
    fetch(`${apiUrl}/whatsapp-consent/customer/preview`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token: linkToken }),
      cache: "no-store",
      referrerPolicy: "no-referrer",
    })
      .then(async (response) => {
        if (!response.ok) throw new Error();
        setPreview((await response.json()) as ConsentPreview);
      })
      .catch(() => {
        setError("This consent link is invalid, expired, or already used.");
      })
      .finally(() => setIsLoading(false));
  }, []);

  async function submitDecision(
    requestedDecision: "accepted" | "declined",
    event?: FormEvent<HTMLFormElement>,
  ) {
    event?.preventDefault();
    if (!token || isLoading) return;
    if (!phoneNumber.trim()) {
      setError("Enter the phone number associated with this consent request.");
      return;
    }
    if (requestedDecision === "accepted" && !affirmative) {
      setError("Select the consent checkbox before opting in.");
      return;
    }

    setIsLoading(true);
    setError("");
    try {
      const response = await fetch(
        `${apiUrl}/whatsapp-consent/customer/decision`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            token,
            decision: requestedDecision,
            phone_number: phoneNumber,
          }),
          cache: "no-store",
          referrerPolicy: "no-referrer",
        },
      );
      if (!response.ok) throw new Error();
      const result = (await response.json()) as { decision: string };
      setDecision(result.decision);
      setToken("");
    } catch {
      setError(
        "Your decision could not be recorded. Check the phone number or request a new link.",
      );
    } finally {
      setIsLoading(false);
    }
  }

  return (
    <main className="whatsapp-consent-page">
      <section className="whatsapp-consent-card">
        <p className="eyebrow">WhatsApp consent</p>
        <h1>Review your messaging choice</h1>
        {isLoading && !preview && <p role="status">Loading consent details...</p>}
        {error && <p className="form-error" role="alert">{error}</p>}
        {decision && (
          <p role="status">
            {decision.includes("accepted")
              ? "Your consent decision has been recorded."
              : "Your decline has been recorded. No campaign consent was granted."}
          </p>
        )}
        {preview && !decision && (
          <>
            <dl className="whatsapp-consent-details">
              <div><dt>Business</dt><dd>{preview.business_display_name}</dd></div>
              <div><dt>Purpose</dt><dd>{preview.purpose}</dd></div>
              <div><dt>Message types</dt><dd>{preview.message_types}</dd></div>
              <div><dt>Frequency</dt><dd>{preview.frequency_description}</dd></div>
              <div><dt>How to withdraw</dt><dd>{preview.withdrawal_instructions}</dd></div>
              <div><dt>Phone confirmation</dt><dd>{preview.phone_confirmation_hint}</dd></div>
            </dl>
            <blockquote>{preview.consent_text}</blockquote>
            <p>Wording version: {preview.consent_text_version}</p>
            <form
              onSubmit={(event) => submitDecision("accepted", event)}
              className="whatsapp-consent-form"
            >
              <label>
                Confirm your WhatsApp phone number
                <input
                  type="tel"
                  autoComplete="tel"
                  value={phoneNumber}
                  onChange={(event) => setPhoneNumber(event.target.value)}
                  required
                />
              </label>
              <label className="whatsapp-consent-checkbox">
                <input
                  type="checkbox"
                  checked={affirmative}
                  onChange={(event) => setAffirmative(event.target.checked)}
                  required
                />
                <span>I have read the details above and explicitly agree to this campaign's WhatsApp messages.</span>
              </label>
              <button
                className="submit-button"
                type="submit"
                disabled={!affirmative || isLoading}
              >
                {isLoading ? "Submitting..." : "I agree"}
              </button>
              <button
                className="modal-cancel"
                type="button"
                disabled={isLoading}
                onClick={() => void submitDecision("declined")}
              >
                Decline
              </button>
            </form>
          </>
        )}
      </section>
    </main>
  );
}
