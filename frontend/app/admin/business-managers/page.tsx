"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";

type BusinessManager = {
  user_id: number;
  first_name: string;
  last_name: string | null;
  email: string;
  phone: string | null;
  status: number;
};

type Result = {
  business_managers: BusinessManager[];
  current_page: number;
  page_size: number;
  total_count: number;
  has_next: boolean;
  has_previous: boolean;
};

export default function AdminBusinessManagers() {
  const router = useRouter();
  const [result, setResult] = useState<Result | null>(null);
  const [page, setPage] = useState(1);
  const [error, setError] = useState("");
  const [successMessage, setSuccessMessage] = useState("");
  const successTimeout = useRef<number | null>(null);
  const [includeArchived, setIncludeArchived] = useState(false);

  useEffect(() => {
    const message = sessionStorage.getItem("admin-business-manager-success");
    if (!message) return;
    sessionStorage.removeItem("admin-business-manager-success");
    setSuccessMessage(message);
  }, []);

  useEffect(() => {
    if (successTimeout.current !== null) {
      window.clearTimeout(successTimeout.current);
      successTimeout.current = null;
    }
    if (!successMessage) return;
    successTimeout.current = window.setTimeout(() => {
      successTimeout.current = null;
      setSuccessMessage("");
    }, 3000);
    return () => {
      if (successTimeout.current !== null) {
        window.clearTimeout(successTimeout.current);
        successTimeout.current = null;
      }
    };
  }, [successMessage]);

  async function updateStatus(manager: BusinessManager, status: number) {
    const response = await fetch(`${apiUrl}/admin/business-managers/${manager.user_id}`, {
      method: "PATCH",
      headers: {
        Authorization: `Bearer ${sessionStorage.getItem("access_token")}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ ...manager, status }),
    });
    if (response.status === 401) {
      sessionStorage.removeItem("access_token");
      router.replace("/");
      return;
    }
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      setError(body.detail || "The Business Manager status could not be changed.");
      return;
    }
    loadManagers();
  }

  async function deleteBusinessManager(manager: BusinessManager) {
    if (!window.confirm("Are you sure you want to delete this Business Manager?")) return;
    const response = await fetch(`${apiUrl}/admin/business-managers/${manager.user_id}`, {
      method: "DELETE",
      headers: { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` },
    });
    if (response.status === 401) {
      sessionStorage.removeItem("access_token");
      router.replace("/");
      return;
    }
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      setError(body.detail || "The Business Manager could not be deleted.");
      return;
    }
    loadManagers();
  }

  async function loadManagers() {
    const token = sessionStorage.getItem("access_token");
    if (!token) {
      router.replace("/");
      return;
    }
    try {
      const response = await fetch(`${apiUrl}/admin/business-managers?page=${page}&page_size=50&include_archived=${includeArchived}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (response.status === 401) {
        sessionStorage.removeItem("access_token");
        router.replace("/");
        return;
      }
      if (!response.ok) throw new Error();
      setResult(await response.json());
      setError("");
    } catch {
      setError("The Business Managers could not be loaded. Please try again.");
    }
  }

  useEffect(() => { loadManagers(); }, [page, includeArchived]);

  if (!result && !error) return <main className="loading-screen">Loading Business Managers...</main>;

  return (
    <section className="leads-content">
      <div className="leads-header">
        <div><p className="eyebrow">Admin workspace</p><h1>Business Managers</h1></div>
        <div>
          <button className="table-action" type="button" onClick={() => { setPage(1); setIncludeArchived((current) => !current); }}>
            {includeArchived ? "Active only" : "Show archived"}
          </button>
          <Link className="submit-button add-customer-button" href="/admin/business-managers/new">+ Add Business Manager</Link>
        </div>
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}
      {successMessage && <p className="success-message" role="status">{successMessage}</p>}
      <div className="leads-table-wrap">
        <table className="leads-table sales-persons-table">
          <thead><tr><th>USER ID</th><th>FIRST NAME</th><th>LAST NAME</th><th>EMAIL</th><th>PHONE</th><th>STATUS</th><th>ACTIONS</th></tr></thead>
          <tbody>
            {result?.business_managers.length === 0 ? <tr><td colSpan={7}>No Business Managers available</td></tr> : result?.business_managers.map((manager) => (
              <tr key={manager.user_id}>
                <td>{manager.user_id}</td><td>{manager.first_name}</td><td>{manager.last_name || "-"}</td><td>{manager.email}</td><td>{manager.phone || "-"}</td>
                <td><span className={`customer-status customer-status-${manager.status}`}>{manager.status === 1 ? "ACTIVE" : "INACTIVE"}</span></td>
                <td className="lead-actions"><Link className="table-action" href={`/admin/business-managers/${manager.user_id}/edit`}>Edit</Link>{manager.status === 0 ? <button className="table-action" type="button" onClick={() => updateStatus(manager, 1)}>Restore</button> : <button className="table-action table-action-danger" type="button" onClick={() => deleteBusinessManager(manager)}>Delete</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="pagination" aria-label="Business Manager pagination"><span>{result && result.total_count > 0 ? (result.current_page - 1) * result.page_size + 1 : 0}-{result ? Math.min(result.current_page * result.page_size, result.total_count) : 0} of {result?.total_count ?? 0}</span><div className="pagination-controls"><button type="button" disabled={!result?.has_previous} onClick={() => setPage((current) => current - 1)}>Previous</button><span>Page {result?.current_page ?? page}</span><button type="button" disabled={!result?.has_next} onClick={() => setPage((current) => current + 1)}>Next</button></div></div>
    </section>
  );
}