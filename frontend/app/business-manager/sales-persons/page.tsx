"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";
type SalesPerson = { user_id: number; first_name: string; last_name: string | null; email: string; phone: string | null; status: number; lead_count: number };

export default function BusinessManagerSalesPersons() {
  const router = useRouter();
  const [people, setPeople] = useState<SalesPerson[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    const token = sessionStorage.getItem("access_token");
    fetch(`${apiUrl}/staff/business-manager/sales-persons`, { headers: { Authorization: `Bearer ${token}` } })
      .then(async (response) => { if (!response.ok) throw new Error(); const body = await response.json(); setPeople(body.sales_persons); })
      .catch(() => { setError("The assigned Sales Persons could not be loaded."); });
  }, [router]);
  return <section className="staff-content"><div className="staff-page-heading"><div><span className="staff-kicker">Team directory</span><h2>Sales Persons</h2><p>Only Sales Persons assigned to your Business Manager account are shown.</p></div></div>{error && <p className="staff-error">{error}</p>}<div className="staff-list">{people.length === 0 && !error ? <div className="staff-empty">No active Sales Persons are assigned yet.</div> : people.map((person) => <a className="staff-list-row" href={`/business-manager/sales-persons/${person.user_id}/leads`} key={person.user_id}><span className="staff-row-avatar">{person.first_name.charAt(0)}</span><span className="staff-row-main"><strong>{person.first_name} {person.last_name || ""}</strong><small>{person.email} · {person.phone || "No phone"}</small></span><span className="staff-row-meta">{person.lead_count} leads</span><span className="staff-row-arrow">View leads</span></a>)}</div></section>;
}
