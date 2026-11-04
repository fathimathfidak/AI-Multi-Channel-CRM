"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import AppSidebar from "../components/AppSidebar";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";

function NavIcon({ name }: { name: "grid" | "leads" | "people" | "sales" | "payments" | "products" | "reports" | "tasks" | "settings" }) {
  if (name === "grid") return <svg aria-hidden="true" viewBox="0 0 24 24"><rect x="4" y="4" width="6" height="6" rx="1" /><rect x="14" y="4" width="6" height="6" rx="1" /><rect x="4" y="14" width="6" height="6" rx="1" /><rect x="14" y="14" width="6" height="6" rx="1" /></svg>;
  if (name === "leads") return <svg aria-hidden="true" viewBox="0 0 24 24"><path d="M5 5h14v14H5z" /><path d="M8 9h8M8 13h5M8 17h3" /></svg>;
  if (name === "people") return <svg aria-hidden="true" viewBox="0 0 24 24"><circle cx="9" cy="8" r="3" /><path d="M3.5 19c.5-3 2.2-4.5 5.5-4.5s5 1.5 5.5 4.5M16 6.5a2.5 2.5 0 0 1 0 5M16 14.5c2.7.2 4.1 1.7 4.5 4.5" /></svg>;
  if (name === "sales") return <svg aria-hidden="true" viewBox="0 0 24 24"><path d="M5 19V9M12 19V5M19 19v-7" /><path d="M3 19h18" /></svg>;
  if (name === "payments") return <svg aria-hidden="true" viewBox="0 0 24 24"><rect x="3" y="6" width="18" height="12" rx="2" /><path d="M3 10h18M7 14h3" /></svg>;
  if (name === "products") return <svg aria-hidden="true" viewBox="0 0 24 24"><path d="m12 3 8 4.5v9L12 21l-8-4.5v-9L12 3Z" /><path d="m4 7.5 8 4.5 8-4.5M12 12v9" /></svg>;
  if (name === "reports") return <svg aria-hidden="true" viewBox="0 0 24 24"><path d="M5 20V10M12 20V4M19 20v-7" /><path d="M3 20h18" /></svg>;
  if (name === "tasks") return <svg aria-hidden="true" viewBox="0 0 24 24"><path d="M6 4h12v16H6z" /><path d="m9 9 1.5 1.5L14 7M9 14h6M9 17h4" /></svg>;
  return <svg aria-hidden="true" viewBox="0 0 24 24"><path d="M12 4.5a2 2 0 0 1 2 2v.3a5.8 5.8 0 0 1 1.8 1l.3-.2a2 2 0 1 1 2 3.5l-.3.2a6 6 0 0 1 0 2.1l.3.2a2 2 0 1 1-2 3.5l-.3-.2a5.8 5.8 0 0 1-1.8 1v.3a2 2 0 1 1-4 0v-.3a5.8 5.8 0 0 1-1.8-1l-.3.2a2 2 0 1 1-2-3.5l.3-.2a6 6 0 0 1 0-2.1l-.3-.2a2 2 0 1 1 2-3.5l.3.2a5.8 5.8 0 0 1 1.8-1v-.3a2 2 0 0 1 2-2Z" /><circle cx="12" cy="12" r="2.2" /></svg>;
}

export default function AdminLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  const router = useRouter();
  const [checking, setChecking] = useState(true);
  const [authorized, setAuthorized] = useState(false);
  const [user, setUser] = useState<{ first_name: string; last_name?: string | null; user_type_id: number } | null>(null);

  useEffect(() => {
    if (typeof window !== "undefined") {
      const searchParams = new URLSearchParams(window.location.search);
      const tokenParam = searchParams.get("access_token");
      if (tokenParam) {
        sessionStorage.setItem("access_token", tokenParam);
      }
      const userIdParam = searchParams.get("user_id");
      if (userIdParam) {
        sessionStorage.setItem("google_business_user_id", userIdParam);
        localStorage.setItem("google_business_user_id", userIdParam);
      }
    }

    const token = sessionStorage.getItem("access_token");
    if (!token) {
      if (typeof window !== "undefined" && window.location.pathname.startsWith("/reviews")) {
        setUser({ first_name: "Admin", last_name: null, user_type_id: 1 });
        setAuthorized(true);
        setChecking(false);
        return;
      }
      router.replace("/");
      return;
    }
    fetch(`${apiUrl}/admin/me`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then(async (response) => {
        if (!response.ok) throw new Error("Unauthorized");
        const body = await response.json();
        setUser(body.user);
        setAuthorized(true);
      })
      .catch(() => {
        if (typeof window !== "undefined" && window.location.pathname.startsWith("/reviews")) {
          setUser({ first_name: "Admin", last_name: null, user_type_id: 1 });
          setAuthorized(true);
          return;
        }
        sessionStorage.removeItem("access_token");
        router.replace("/");
      })
      .finally(() => setChecking(false));
  }, [router]);

  function signOut() {
    sessionStorage.removeItem("access_token");
    setAuthorized(false);
    router.replace("/");
  }

  if (checking || !authorized || !user) return <main className="loading-screen">Checking access...</main>;

  return (
    <main className="admin-shell">
      <AppSidebar user={user} onSignOut={signOut} />
      <div className="admin-main-content">{children}</div>
    </main>
  );
}
