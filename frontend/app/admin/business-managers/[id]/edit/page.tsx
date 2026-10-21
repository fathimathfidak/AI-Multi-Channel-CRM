"use client";

import { FormEvent, useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";
const namePattern = /^\p{L}+(?: +\p{L}+)*$/u;
const emailPattern = /^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\.[A-Za-z]{2,}$/;

type Manager = {
  user_id: number;
  first_name: string;
  last_name: string | null;
  email: string;
  phone: string | null;
  status: number;
};

type SalesPerson = {
  user_id: number;
  first_name: string;
  last_name: string | null;
  email: string;
  phone: string | null;
};

function EyeIcon({ isVisible }: { isVisible: boolean }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className="eye-icon">
      {isVisible ? <path d="m4 4 16 16M10.6 10.6a2 2 0 0 0 2.8 2.8M9.9 5.3A10.8 10.8 0 0 1 12 5c5 0 8.5 5 8.5 5a15 15 0 0 1-3.1 3.3M6.3 7.1C4.5 8.5 3.5 10 3.5 10S7 15 12 15c.7 0 1.3-.1 1.9-.2" /> : <><path d="M3.5 12S7 7 12 7s8.5 5 8.5 5-3.5 5-8.5 5-8.5-5-8.5-5Z" /><circle cx="12" cy="12" r="2" /></>}
      {isVisible ? <><path d="M3.5 12S7 7 12 7s8.5 5 8.5 5-3.5 5-8.5 5-8.5-5-8.5-5Z" /><circle cx="12" cy="12" r="2" /></> : <path d="m4 4 16 16M10.6 10.6a2 2 0 0 0 2.8 2.8M9.9 5.3A10.8 10.8 0 0 1 12 5c5 0 8.5 5 8.5 5a15 15 0 0 1 3.1 3.3M6.3 7.1C4.5 8.5 3.5 10 3.5 10S7 15 12 15c.7 0 1.3-.1 1.9-.2" />}
    </svg>
  );
}

export default function EditBusinessManager() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const [manager, setManager] = useState<Manager | null>(null);
  const [assignedSalesPersons, setAssignedSalesPersons] = useState<SalesPerson[]>([]);
  const [availableSalesPersons, setAvailableSalesPersons] = useState<SalesPerson[]>([]);
  const [selectedSalesPerson, setSelectedSalesPerson] = useState("");
  const [error, setError] = useState("");
  const [assignmentError, setAssignmentError] = useState("");
  const [saving, setSaving] = useState(false);
  const [assignmentSaving, setAssignmentSaving] = useState(false);
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [isPasswordVisible, setIsPasswordVisible] = useState(false);
  const [isConfirmPasswordVisible, setIsConfirmPasswordVisible] = useState(false);

  async function loadAssignments(businessManagerId: number) {
    const response = await fetch(`${apiUrl}/admin/business-managers/${businessManagerId}/assignments`, {
      headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` },
    });
    if (!response.ok) throw new Error("Unable to load assigned Sales Persons");
    const body = await response.json();
    setAssignedSalesPersons(body.assigned_sales_persons);
    setAvailableSalesPersons(body.available_sales_persons);
  }

  useEffect(() => {
    fetch(`${apiUrl}/admin/business-managers/${params.id}`, {
      headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` },
    })
      .then(async (response) => {
        if (response.status === 401) { router.replace("/"); return; }
        if (!response.ok) throw new Error();
        const body = await response.json();
        setManager(body.business_manager);
        if (body.business_manager.status === 1) await loadAssignments(body.business_manager.user_id);
      })
      .catch(() => setError("The Business Manager could not be loaded."));
  }, [params.id, router]);

  function update(field: keyof Manager, value: string | number) {
    setManager((current) => current ? { ...current, [field]: value } : current);
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!manager) return;
    setError("");
    const firstName = manager.first_name.trim();
    const lastName = manager.last_name?.trim() || null;
    if (!firstName) { setError("First name is required."); return; }
    if (!namePattern.test(firstName)) { setError("Please enter a valid first name using letters only."); return; }
    if (lastName && !namePattern.test(lastName)) { setError("Please enter a valid last name using letters only."); return; }
    if (!emailPattern.test(manager.email.trim())) { setError("Please enter a valid email address."); return; }
    setSaving(true);
    try {
      const response = await fetch(`${apiUrl}/admin/business-managers/${manager.user_id}`, {
        method: "PATCH",
        headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}`, "Content-Type": "application/json" },
        body: JSON.stringify({ ...manager, first_name: firstName, last_name: lastName, email: manager.email.trim() }),
      });
      const body = await response.json().catch(() => ({}));
      if (response.status === 401) { router.replace("/"); return; }
      if (!response.ok) throw new Error(body.detail || "Unable to update Business Manager");
      sessionStorage.setItem("admin-business-manager-success", "Business Manager updated successfully.");
      router.push("/admin/business-managers");
    } catch (requestError) { setError(requestError instanceof Error ? requestError.message : "Unable to update Business Manager"); }
    finally { setSaving(false); }
  }

  async function assignSalesPerson() {
    if (!manager || !selectedSalesPerson) return;
    setAssignmentSaving(true); setAssignmentError("");
    try {
      const response = await fetch(`${apiUrl}/admin/business-managers/${manager.user_id}/assignments`, {
        method: "POST",
        headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}`, "Content-Type": "application/json" },
        body: JSON.stringify({ sales_person_id: Number(selectedSalesPerson) }),
      });
      const body = await response.json().catch(() => ({}));
      if (response.status === 401) { router.replace("/"); return; }
      if (!response.ok) throw new Error(body.detail || "Unable to assign Sales Person");
      setSelectedSalesPerson("");
      await loadAssignments(manager.user_id);
    } catch (requestError) { setAssignmentError(requestError instanceof Error ? requestError.message : "Unable to assign Sales Person"); }
    finally { setAssignmentSaving(false); }
  }

  async function unassignSalesPerson(salesPersonId: number) {
    if (!manager) return;
    setAssignmentSaving(true); setAssignmentError("");
    try {
      const response = await fetch(`${apiUrl}/admin/business-managers/${manager.user_id}/assignments/${salesPersonId}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` },
      });
      const body = await response.json().catch(() => ({}));
      if (response.status === 401) { router.replace("/"); return; }
      if (!response.ok) throw new Error(body.detail || "Unable to unassign Sales Person");
      await loadAssignments(manager.user_id);
    } catch (requestError) { setAssignmentError(requestError instanceof Error ? requestError.message : "Unable to unassign Sales Person"); }
    finally { setAssignmentSaving(false); }
  }

  if (!manager && !error) return <main className="loading-screen">Loading Business Manager...</main>;

  return (
    <section className="leads-content sales-person-form-page">
      <div className="leads-header"><div><p className="eyebrow">Admin workspace</p><h1>Edit Business Manager</h1></div></div>
      {manager && <form className="edit-modal sales-person-form" onSubmit={save}>
        <div className="edit-grid">
          <label>First Name *<input value={manager.first_name} onChange={(event) => update("first_name", event.target.value)} /></label>
          <label>Last Name<input value={manager.last_name || ""} onChange={(event) => update("last_name", event.target.value)} /></label>
          <label>Email *<input type="email" value={manager.email} onChange={(event) => update("email", event.target.value)} /></label>
          <label>Phone<input value={manager.phone || ""} onChange={(event) => update("phone", event.target.value)} /></label>
          <label>Password<div className="input-wrap"><input type={isPasswordVisible ? "text" : "password"} autoComplete="new-password" value={password} onChange={(event) => setPassword(event.target.value)} /><button className="visibility-button" type="button" aria-label={isPasswordVisible ? "Hide password" : "Show password"} onClick={() => setIsPasswordVisible((current) => !current)}><EyeIcon isVisible={isPasswordVisible} /></button></div></label>
          <label>Confirm Password<div className="input-wrap"><input type={isConfirmPasswordVisible ? "text" : "password"} autoComplete="new-password" value={confirmPassword} onChange={(event) => setConfirmPassword(event.target.value)} /><button className="visibility-button" type="button" aria-label={isConfirmPasswordVisible ? "Hide confirm password" : "Show confirm password"} onClick={() => setIsConfirmPasswordVisible((current) => !current)}><EyeIcon isVisible={isConfirmPasswordVisible} /></button></div></label>
          <label>Status *<select value={manager.status} onChange={(event) => update("status", Number(event.target.value))}><option value={1}>ACTIVE</option><option value={2}>INACTIVE</option></select></label>
        </div>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="modal-actions"><Link className="modal-cancel" href="/admin/business-managers">Cancel</Link><button className="submit-button" type="submit" disabled={saving}>{saving ? "Saving..." : "Save changes"}</button></div>
      </form>}
      {manager?.status === 1 && <section className="edit-modal sales-person-form">
        <div className="leads-header"><div><p className="eyebrow">Team management</p><h2>Team Management</h2></div></div>
        {assignmentError && <p className="form-error" role="alert">{assignmentError}</p>}
        <div style={{ display: "flex", alignItems: "end", gap: "0.75rem", width: "100%", flexWrap: "wrap" }}>
          <label style={{ display: "grid", flex: "1 1 240px", gap: "0.45rem", color: "var(--ink)", fontSize: "0.78rem", fontWeight: 650 }}>
            Assign Sales Person
            <select value={selectedSalesPerson} onChange={(event) => setSelectedSalesPerson(event.target.value)} style={{ minHeight: "2.75rem", width: "100%", padding: "0.7rem 0.75rem", border: "1px solid var(--line)", borderRadius: "6px", background: "#fff", color: "var(--ink)", font: "inherit" }}>
              <option value="">Select a Sales Person</option>
              {availableSalesPersons.map((salesPerson) => <option key={salesPerson.user_id} value={salesPerson.user_id}>{salesPerson.first_name} {salesPerson.last_name || ""}</option>)}
            </select>
          </label>
          <button className="submit-button" type="button" disabled={!selectedSalesPerson || assignmentSaving} onClick={assignSalesPerson}>{assignmentSaving ? "Saving..." : "+ Assign Sales Person"}</button>
        </div>
        <div style={{ width: "100%", marginTop: "1.5rem" }}>
          <h3 style={{ margin: "0 0 0.25rem", color: "var(--ink)", fontSize: "1rem" }}>Assigned Sales Persons</h3>
          {assignedSalesPersons.length === 0 ? <p>No Sales Persons assigned.</p> : assignedSalesPersons.map((salesPerson) => <div key={salesPerson.user_id} style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "1rem", width: "100%", minHeight: "4.5rem", padding: "0.85rem 0", borderBottom: "1px solid var(--line)", flexWrap: "wrap" }}><div style={{ minWidth: 0 }}><strong style={{ display: "block", color: "var(--ink)" }}>{salesPerson.first_name} {salesPerson.last_name || ""}</strong><span style={{ display: "block", marginTop: "0.25rem", color: "var(--muted)", fontSize: "0.82rem", overflowWrap: "anywhere" }}>{salesPerson.email}</span></div><button className="table-action table-action-danger" type="button" disabled={assignmentSaving} onClick={() => unassignSalesPerson(salesPerson.user_id)}>Unassign</button></div>)}
        </div>
      </section>}
    </section>
  );
}
