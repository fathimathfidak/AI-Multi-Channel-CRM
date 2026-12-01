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
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("all");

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
      if (/^\d+$/.test(search)) {
        const allManagers: BusinessManager[] = [];
        let currentPage = 1;
        let hasNextPage = true;
        while (hasNextPage) {
          const params = new URLSearchParams({
            page: String(currentPage),
            page_size: "50",
            include_archived: String(includeArchived),
            status,
          });
          const response = await fetch(`${apiUrl}/admin/business-managers?${params.toString()}`, {
            headers: { Authorization: `Bearer ${token}` },
          });
          if (response.status === 401) {
            sessionStorage.removeItem("access_token");
            router.replace("/");
            return;
          }
          if (!response.ok) throw new Error();
          const body: Result = await response.json();
          allManagers.push(...body.business_managers);
          hasNextPage = body.has_next;
          currentPage += 1;
        }
        const matches = allManagers.filter((manager) =>
          String(manager.user_id).includes(search)
          || (manager.phone ?? "").replace(/\D/g, "").includes(search)
        );
        const totalPages = Math.ceil(matches.length / 50);
        setResult({
          business_managers: matches.slice((page - 1) * 50, page * 50),
          current_page: page,
          page_size: 50,
          total_count: matches.length,
          has_next: page < totalPages,
          has_previous: page > 1,
        });
        setError("");
        return;
      }

      const params = new URLSearchParams({
        page: String(page),
        page_size: "50",
        include_archived: String(includeArchived),
        status,
      });
      if (search) params.set("search", search);
      const response = await fetch(`${apiUrl}/admin/business-managers?${params.toString()}`, {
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

  useEffect(() => {
    const timeout = window.setTimeout(() => {
      setSearch(searchInput.trim());
      setPage(1);
    }, 250);
    return () => window.clearTimeout(timeout);
  }, [searchInput]);

  useEffect(() => { loadManagers(); }, [page, includeArchived, search, status]);

  function clearFilters() {
    setSearchInput("");
    setSearch("");
    setStatus("all");
    setPage(1);
  }

  const hasActiveFilters = Boolean(searchInput.trim() || status !== "all");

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
      <div className="person-filter-panel" aria-label="Filter Business Managers">
        <label className="person-filter-search">
          Search Business Managers
          <input
            type="search"
            value={searchInput}
            placeholder="Search by name, email, or phone..."
            onChange={(event) => setSearchInput(event.target.value)}
          />
        </label>
        <label>
          Status
          <select
            value={status}
            onChange={(event) => {
              setStatus(event.target.value);
              setPage(1);
            }}
          >
            <option value="all">All</option>
            <option value="active">Active</option>
            <option value="inactive">Inactive</option>
          </select>
        </label>
        <button
          className="lead-filter-reset"
          type="button"
          onClick={clearFilters}
          disabled={!hasActiveFilters}
        >
          Clear Filters
        </button>
      </div>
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