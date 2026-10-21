"use client";

import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";

type FollowUp = {
  follow_id: number;
  lead_id: number;
  lead_name: string | null;
  lead_email: string | null;
  lead_phone: string | null;
  sales_person_id: number;
  sales_person_name: string;
  sales_person_email: string | null;
  f_datetime: string;
  f_next_datetime: string | null;
  type_name: string;
  status_name: string;
  purpose_name: string;
  f_notes: string | null;
  created_by: number;
  created_by_name: string;
  created_by_email: string | null;
  created_at: string | null;
};

function formatDate(value: string | null) {
  return value ? new Date(`${value}Z`).toLocaleString() : "-";
}

export default function SalesPersonFollowUpDetail() {
  const router = useRouter();
  const params = useParams<{ follow_id: string }>();
  const [followUp, setFollowUp] = useState<FollowUp | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    fetch(`${apiUrl}/sales-person/follow-ups/${params.follow_id}`, {
      headers: {
        Authorization: `Bearer ${sessionStorage.getItem("access_token")}`,
      },
    })
      .then(async (response) => {
        const body = await response.json().catch(() => ({}));
        if (!response.ok) {
          throw new Error(body.detail || "Follow-Up could not be loaded.");
        }
        setFollowUp(body.follow_up);
      })
      .catch((requestError) => setError(
        requestError instanceof Error
          ? requestError.message
          : "Follow-Up could not be loaded.",
      ));
  }, [params.follow_id]);

  if (!followUp && !error) {
    return <main className="staff-loading">Loading Follow-Up...</main>;
  }

  if (error) {
    return (
      <section className="staff-content staff-task-page">
        <div className="staff-page-heading">
          <span className="staff-kicker">Sales activity</span>
          <h2>Follow-Up Details</h2>
        </div>
        <p className="staff-error" role="alert">{error}</p>
        <button
          className="staff-secondary-button"
          type="button"
          onClick={() => router.push("/sales-person/follow-ups")}
        >
          Back to Follow-Ups
        </button>
      </section>
    );
  }

  if (!followUp) return null;

  return (
    <section className="staff-content staff-task-page">
      <div className="staff-page-heading">
        <span className="staff-kicker">Sales activity</span>
        <h2>Follow-Up Details</h2>
        <p>Follow-Up #{followUp.follow_id}</p>
      </div>
      <dl className="staff-task-detail-grid staff-follow-up-detail-grid">
        <div><dt>Follow-Up ID</dt><dd>{followUp.follow_id}</dd></div>
        <div><dt>Lead Information</dt><dd>{followUp.lead_name || `Lead ${followUp.lead_id}`}<br />{followUp.lead_email || "-"}<br />{followUp.lead_phone || "-"}</dd></div>
        <div><dt>Sales Person</dt><dd>{followUp.sales_person_name}<br />{followUp.sales_person_email || "-"}</dd></div>
        <div><dt>Scheduled Date &amp; Time</dt><dd>{formatDate(followUp.f_datetime)}</dd></div>
        <div><dt>Next Date &amp; Time</dt><dd>{formatDate(followUp.f_next_datetime)}</dd></div>
        <div><dt>Type</dt><dd>{followUp.type_name}</dd></div>
        <div><dt>Purpose</dt><dd>{followUp.purpose_name}</dd></div>
        <div><dt>Status</dt><dd>{followUp.status_name}</dd></div>
        <div><dt>Created By</dt><dd>{followUp.created_by_name || followUp.created_by}<br />{followUp.created_by_email || "-"}</dd></div>
        <div><dt>Created At</dt><dd>{formatDate(followUp.created_at)}</dd></div>
        <div className="staff-task-wide"><dt>Notes</dt><dd>{followUp.f_notes || "-"}</dd></div>
      </dl>
      <div className="staff-task-actions">
        <button
          className="staff-secondary-button"
          type="button"
          onClick={() => router.push("/sales-person/follow-ups")}
        >
          Back to Follow-Ups
        </button>
      </div>
    </section>
  );
}