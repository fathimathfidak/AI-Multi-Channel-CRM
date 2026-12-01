"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";
type SalesPerson = { user_id: number; first_name: string; last_name: string | null; email: string; phone: string | null; status: number; lead_count: number };
type SalesPersonsResponse = {
  sales_persons: SalesPerson[];
  current_page: number;
  page_size: number;
  total_count: number;
  total_pages: number;
  has_next: boolean;
  has_previous: boolean;
};

export default function BusinessManagerSalesPersons() {
  const router = useRouter();
  const [people, setPeople] = useState<SalesPerson[]>([]);
  const [result, setResult] = useState<SalesPersonsResponse | null>(null);
  const [page, setPage] = useState(1);
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("all");
  const [error, setError] = useState("");

  useEffect(() => {
    const timeout = window.setTimeout(() => {
      setSearch(searchInput.trim());
      setPage(1);
    }, 250);
    return () => window.clearTimeout(timeout);
  }, [searchInput]);

  useEffect(() => {
    const token = sessionStorage.getItem("access_token");
    let cancelled = false;
    const loadSalesPersons = async () => {
      try {
        if (/^\d+$/.test(search)) {
          const allPeople: SalesPerson[] = [];
          let currentPage = 1;
          let hasNextPage = true;
          while (hasNextPage) {
            const params = new URLSearchParams({
              page: String(currentPage),
              page_size: "50",
              status,
            });
            const response = await fetch(`${apiUrl}/staff/business-manager/sales-persons?${params.toString()}`, {
              headers: { Authorization: `Bearer ${token}` },
            });
            if (cancelled) return;
            if (!response.ok) throw new Error();
            const body: SalesPersonsResponse = await response.json();
            allPeople.push(...body.sales_persons);
            hasNextPage = body.has_next;
            currentPage += 1;
          }
          if (cancelled) return;
          const matches = allPeople.filter((person) =>
            String(person.user_id).includes(search)
            || (person.phone ?? "").replace(/\D/g, "").includes(search)
          );
          const totalPages = Math.ceil(matches.length / 50);
          const visiblePeople = matches.slice((page - 1) * 50, page * 50);
          setPeople(visiblePeople);
          setResult({
            sales_persons: visiblePeople,
            current_page: page,
            page_size: 50,
            total_count: matches.length,
            total_pages: totalPages,
            has_next: page < totalPages,
            has_previous: page > 1,
          });
          setError("");
          return;
        }

        const params = new URLSearchParams({
          page: String(page),
          page_size: "50",
          status,
        });
        if (search) params.set("search", search);
        const response = await fetch(`${apiUrl}/staff/business-manager/sales-persons?${params.toString()}`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (cancelled) return;
        if (!response.ok) throw new Error();
        const body: SalesPersonsResponse = await response.json();
        setResult(body);
        setPeople(body.sales_persons);
        setError("");
      } catch {
        if (!cancelled) setError("The assigned Sales Persons could not be loaded.");
      }
    };
    void loadSalesPersons();
    return () => { cancelled = true; };
  }, [page, router, search, status]);

  function clearFilters() {
    setSearchInput("");
    setSearch("");
    setStatus("all");
    setPage(1);
  }

  const hasActiveFilters = Boolean(searchInput.trim() || status !== "all");

  return (
    <section className="staff-content">
      <div className="staff-page-heading">
        <div>
          <span className="staff-kicker">Team directory</span>
          <h2>Sales Persons</h2>
          <p>Only Sales Persons assigned to your Business Manager account are shown.</p>
        </div>
      </div>
      {error && <p className="staff-error">{error}</p>}
      <div className="person-filter-panel" aria-label="Filter Sales Persons">
        <label className="person-filter-search">
          Search Sales Persons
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
      <div className="staff-list">
        {people.length === 0 && !error ? (
          <div className="staff-empty">No Sales Persons match your filters.</div>
        ) : people.map((person) => (
          <a className="staff-list-row" href={`/business-manager/sales-persons/${person.user_id}/leads`} key={person.user_id}>
            <span className="staff-row-avatar">{person.first_name.charAt(0)}</span>
            <span className="staff-row-main">
              <strong>{person.first_name} {person.last_name || ""}</strong>
              <small>{person.email} · {person.phone || "No phone"}</small>
            </span>
            <span className="staff-row-meta">{person.lead_count} leads</span>
            <span className="staff-row-arrow">View leads</span>
          </a>
        ))}
      </div>
      <div className="pagination" aria-label="Business Manager Sales Person pagination">
        <span>{result && result.total_count > 0 ? (result.current_page - 1) * result.page_size + 1 : 0}-{result ? Math.min(result.current_page * result.page_size, result.total_count) : 0} of {result?.total_count ?? 0}</span>
        <div className="pagination-controls">
          <button type="button" disabled={!result?.has_previous} onClick={() => setPage((current) => current - 1)}>Previous</button>
          <span>Page {result?.current_page ?? page}</span>
          <button type="button" disabled={!result?.has_next} onClick={() => setPage((current) => current + 1)}>Next</button>
        </div>
      </div>
    </section>
  );
}
