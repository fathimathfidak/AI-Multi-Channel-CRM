"use client";

import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

type User = {
  first_name: string;
  last_name?: string | null;
  user_type_id: number;
};

type AppSidebarProps = {
  user: User;
  onSignOut: () => void;
};

type AdminIconName = "grid" | "leads" | "people" | "sales" | "payments" | "products" | "social" | "reviews" | "reports" | "tasks" | "settings" | "email";

function NavIcon({ name }: { name: AdminIconName }) {
  if (name === "email") return <svg aria-hidden="true" viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="14" rx="2" /><path d="m4 7 8 6 8-6" /></svg>;
  if (name === "grid") return <svg aria-hidden="true" viewBox="0 0 24 24"><rect x="4" y="4" width="6" height="6" rx="1" /><rect x="14" y="4" width="6" height="6" rx="1" /><rect x="4" y="14" width="6" height="6" rx="1" /><rect x="14" y="14" width="6" height="6" rx="1" /></svg>;
  if (name === "leads") return <svg aria-hidden="true" viewBox="0 0 24 24"><path d="M5 5h14v14H5z" /><path d="M8 9h8M8 13h5M8 17h3" /></svg>;
  if (name === "people") return <svg aria-hidden="true" viewBox="0 0 24 24"><circle cx="9" cy="8" r="3" /><path d="M3.5 19c.5-3 2.2-4.5 5.5-4.5s5 1.5 5.5 4.5M16 6.5a2.5 2.5 0 0 1 0 5M16 14.5c2.7.2 4.1 1.7 4.5 4.5" /></svg>;
  if (name === "sales") return <svg aria-hidden="true" viewBox="0 0 24 24"><path d="M5 19V9M12 19V5M19 19v-7" /><path d="M3 19h18" /></svg>;
  if (name === "payments") return <svg aria-hidden="true" viewBox="0 0 24 24"><rect x="3" y="6" width="18" height="12" rx="2" /><path d="M3 10h18M7 14h3" /></svg>;
  if (name === "products") return <svg aria-hidden="true" viewBox="0 0 24 24"><path d="m12 3 8 4.5v9L12 21l-8-4.5v-9L12 3Z" /><path d="m4 7.5 8 4.5 8-4.5M12 12v9" /></svg>;
  if (name === "social") return <svg aria-hidden="true" viewBox="0 0 24 24"><rect x="4" y="4" width="16" height="16" rx="2" /><path d="M8 15l3-3 2 2 3-4M8 8h.01" /></svg>;
  if (name === "reviews") return <svg aria-hidden="true" viewBox="0 0 24 24"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"/></svg>;
  if (name === "reports") return <svg aria-hidden="true" viewBox="0 0 24 24"><path d="M5 20V10M12 20V4M19 20v-7" /><path d="M3 20h18" /></svg>;
  if (name === "tasks") return <svg aria-hidden="true" viewBox="0 0 24 24"><path d="M6 4h12v16H6z" /><path d="m9 9 1.5 1.5L14 7M9 14h6M9 17h4" /></svg>;
  return <svg aria-hidden="true" viewBox="0 0 24 24"><path d="M12 4.5a2 2 0 0 1 2 2v.3a5.8 5.8 0 0 1 1.8 1l.3-.2a2 2 0 1 1 2 3.5l-.3.2a6 6 0 0 1 0 2.1l.3.2a2 2 0 1 1-2 3.5l-.3-.2a5.8 5.8 0 0 1-1.8 1v.3a2 2 0 1 1-4 0v-.3a5.8 5.8 0 0 1-1.8-1l-.3.2a2 2 0 1 1-2-3.5l.3-.2a6 6 0 0 1 0-2.1l-.3-.2a2 2 0 1 1 2-3.5l.3.2a5.8 5.8 0 0 1 1.8-1v-.3a2 2 0 0 1 2-2Z" /><circle cx="12" cy="12" r="2.2" /></svg>;
}

export default function AppSidebar({ user, onSignOut }: AppSidebarProps) {
  const pathname = usePathname();
  const [settingsOpen, setSettingsOpen] = useState(false);
  const isAdmin = user.user_type_id === 1;
  const isBusinessManager = user.user_type_id === 2;
  const basePath = isBusinessManager ? "/business-manager" : "/sales-person";
  const settingsActive = pathname.startsWith("/admin/settings");

  useEffect(() => {
    if (isAdmin) setSettingsOpen(settingsActive);
  }, [isAdmin, settingsActive]);

  if (isAdmin) {
    return (
      <aside className="sidebar">
        <div className="admin-brand">
          <div className="brand-mark" aria-hidden="true"><span /><span /><span /></div>
          <div><strong>AI Multi-Channel</strong><span>CRM workspace</span></div>
        </div>
        <nav aria-label="Admin navigation">
          <p className="nav-label">Workspace</p>
          <a className={pathname === "/admin/dashboard" ? "nav-active" : undefined} href="/admin/dashboard"><NavIcon name="grid" /><span>Dashboard</span></a>
          <a className={pathname === "/admin/leads" ? "nav-active" : undefined} href="/admin/leads"><NavIcon name="leads" /><span>Leads</span></a>
          <a className={pathname.startsWith("/admin/email") ? "nav-active" : undefined} href="/admin/email"><NavIcon name="email" /><span>Email</span></a>
          <a className={pathname === "/admin/sales-persons" ? "nav-active" : undefined} href="/admin/sales-persons"><NavIcon name="people" /><span>Sales Persons</span></a>
          <a className={pathname.startsWith("/admin/business-managers") ? "nav-active" : undefined} href="/admin/business-managers"><NavIcon name="people" /><span>Business Managers</span></a>
          <a className={pathname === "/admin/sales" ? "nav-active" : undefined} href="/admin/sales"><NavIcon name="sales" /><span>Sales</span></a>
          <a className={pathname.startsWith("/admin/tasks") ? "nav-active" : undefined} href="/admin/tasks"><NavIcon name="tasks" /><span>Tasks</span></a>
          <a className={pathname === "/admin/payments" ? "nav-active" : undefined} href="/admin/payments"><NavIcon name="payments" /><span>Payments</span></a>
          <a className={pathname === "/admin/products" ? "nav-active" : undefined} href="/admin/products"><NavIcon name="products" /><span>Products</span></a>
          <a className={pathname.startsWith("/admin/social-media-posts") ? "nav-active" : undefined} href="/admin/social-media-posts"><NavIcon name="social" /><span>Social Media Posts</span></a>
          <a className={pathname.startsWith("/reviews") ? "nav-active" : undefined} href="/reviews"><NavIcon name="reviews" /><span>Customer Reviews</span></a>
          <a className={pathname === "/admin/company-reports" ? "nav-active" : undefined} href="/admin/company-reports"><NavIcon name="reports" /><span>Company Reports</span></a>
          <a className={settingsActive ? "nav-active" : undefined} href="/admin/settings" aria-expanded={settingsOpen} onClick={() => setSettingsOpen(true)}><NavIcon name="settings" /><span>Settings</span></a>
          {settingsOpen && <div className="settings-nav-submenu"><a className={pathname === "/admin/settings" ? "nav-active" : undefined} href="/admin/settings"><span>Profile</span></a><a className={pathname === "/admin/settings/change-password" ? "nav-active" : undefined} href="/admin/settings/change-password"><span>Change Password</span></a><a className={pathname.startsWith("/admin/settings/integrations") ? "nav-active" : undefined} href="/admin/settings/integrations/instagram"><span>Integrations</span></a></div>}
          <button className="sidebar-logout" type="button" onClick={onSignOut}><span>Logout</span></button>
        </nav>
        <div className="admin-profile" style={{ marginTop: "auto" }}><span className="profile-avatar">A</span><div><strong>Admin workspace</strong><span>Administrator</span></div></div>
      </aside>
    );
  }

  const title = isBusinessManager ? "Business Manager" : "Sales Person";
  return (
    <aside className="staff-sidebar">
      <div className="staff-brand"><span className="staff-brand-mark"><i /><i /><i /></span><span><strong>AI Multi-Channel</strong><small>Staff workspace</small></span></div>
      <nav className="staff-nav" aria-label="Staff navigation">
        <p className="staff-nav-label">Workspace</p>
        <a className={pathname === basePath ? "staff-nav-active" : undefined} href={basePath}>Dashboard</a>
        {isBusinessManager ? <><a className={pathname.startsWith(`${basePath}/sales-persons`) ? "staff-nav-active" : undefined} href={`${basePath}/sales-persons`}>Sales Persons</a><a className={pathname.startsWith(`${basePath}/tasks`) ? "staff-nav-active" : undefined} href={`${basePath}/tasks`}>Tasks</a></> : <><a className={pathname.startsWith(`${basePath}/leads`) ? "staff-nav-active" : undefined} href={`${basePath}/leads`}>Leads</a><a className={pathname.startsWith(`${basePath}/messages`) ? "staff-nav-active" : undefined} href={`${basePath}/messages`}>Messages</a><a className={pathname.startsWith(`${basePath}/email`) ? "staff-nav-active" : undefined} href={`${basePath}/email`}>Email</a><a className={pathname.startsWith(`${basePath}/tasks`) ? "staff-nav-active" : undefined} href={`${basePath}/tasks`}>Tasks</a></>}
      </nav>
      <div className="staff-user"><span className="staff-user-avatar">{user.first_name.charAt(0)}</span><span><strong>{user.first_name} {user.last_name || ""}</strong><small>{title}</small></span></div>
      <button className="staff-sign-out" type="button" onClick={onSignOut}>Sign out</button>
    </aside>
  );
}
