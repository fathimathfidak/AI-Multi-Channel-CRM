"use client";

import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import styles from "./page.module.css";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";

type FacebookAccount = {
  social_account_id: number;
  platform: "Facebook";
  external_account_id_masked: string;
  username: string;
  account_type: string;
  token_expires_at: string | null;
  granted_scopes: string;
  status: number;
};

function authHeaders() {
  return { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` };
}

export default function FacebookIntegrationPage() {
  const searchParams = useSearchParams();
  const [accounts, setAccounts] = useState<FacebookAccount[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const requestJson = useCallback(async (path: string, init?: RequestInit) => {
    const response = await fetch(`${apiUrl}${path}`, {
      ...init,
      headers: { ...authHeaders(), ...init?.headers },
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || "Facebook request failed.");
    return data;
  }, []);

  const loadAccounts = useCallback(async () => {
    const status = await requestJson("/admin/settings/integrations/facebook");
    setAccounts((status.accounts as FacebookAccount[]) || []);
  }, [requestJson]);

  useEffect(() => {
    const outcome = searchParams.get("facebook");
    if (outcome === "connected") setNotice("Facebook Page connected successfully.");
    if (outcome === "denied") setError("Facebook authorization was declined.");
    if (outcome === "no_pages") setError("No managed Facebook Pages found. Ensure your Facebook account manages at least one Page.");
    if (outcome === "failed") setError("Facebook connection could not be completed. Try again.");
    loadAccounts()
      .catch((loadError: unknown) => setError(loadError instanceof Error ? loadError.message : "Unable to load Facebook integration."))
      .finally(() => setLoading(false));
  }, [loadAccounts, searchParams]);

  async function connectFacebook() {
    setBusy(true);
    setError("");
    try {
      const data = await requestJson("/admin/settings/integrations/facebook/connect");
      window.location.assign(data.authorization_url as string);
    } catch (connectError) {
      setError(connectError instanceof Error ? connectError.message : "Unable to start Facebook connection.");
      setBusy(false);
    }
  }

  async function subscribeFacebookFeed(account: FacebookAccount) {
    setBusy(true);
    setError("");
    try {
      await requestJson(
        `/admin/settings/integrations/facebook/${account.social_account_id}/subscribe-feed`,
        { method: "POST" },
      );
      setNotice(`Feed events subscribed for "${account.username}".`);
    } catch (subscriptionError) {
      setError(subscriptionError instanceof Error ? subscriptionError.message : "Unable to subscribe Facebook Page feed events.");
    } finally {
      setBusy(false);
    }
  }

  async function disconnectFacebook(account: FacebookAccount) {
    if (!window.confirm(`Disconnect Facebook Page "${account.username}"?`)) return;
    setBusy(true);
    setError("");
    try {
      await requestJson(`/admin/settings/integrations/facebook/${account.social_account_id}/disconnect`, { method: "POST" });
      await loadAccounts();
      setNotice(`"${account.username}" disconnected.`);
    } catch (disconnectError) {
      setError(disconnectError instanceof Error ? disconnectError.message : "Unable to disconnect Facebook Page.");
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <main className="loading-screen">Loading Facebook integration...</main>;

  return (
    <section className={`dashboard-content ${styles.page}`}>
      <p className="eyebrow">Admin workspace / Settings / Integrations</p>
      <nav className={styles.tabNav} aria-label="Integrations navigation">
        <Link href="/admin/settings/integrations/instagram">Instagram</Link>
        <Link href="/admin/settings/integrations/facebook" className={styles.activeTab}>Facebook</Link>
      </nav>

      <div className={styles.header}>
        <div>
          <h1>Facebook Integration</h1>
          <p className={styles.intro}>
            Connect your Facebook Page using Facebook Login for Business to enable vehicle publishing and automated comment management.
          </p>
        </div>
        <button className="submit-button" type="button" disabled={busy} onClick={connectFacebook}>
          {accounts.length ? "Reconnect Facebook" : "Connect Facebook"}
        </button>
      </div>

      {error && <p className="form-error" role="alert">{error}</p>}
      {notice && <p className="success-message" role="status">{notice}</p>}

      {accounts.length === 0 ? (
        <section className={styles.emptyState}>
          <h2>Facebook is not connected</h2>
          <p>Click "Connect Facebook" to authorize your business Page via Facebook Login for Business.</p>
        </section>
      ) : (
        <section className={styles.accountSection}>
          <div className={styles.accountHeader}>
            <div>
              <h2>Connected Facebook Pages</h2>
              <p>Page Access Tokens are stored securely using encryption and are never shown in the UI.</p>
            </div>
          </div>
          <div className={styles.accountList}>
            {accounts.map((account) => (
              <article className={styles.accountRow} key={account.social_account_id}>
                <div className={styles.accountSelect}>
                  <span className={styles.accountGlyph} aria-hidden="true">FB</span>
                  <span>
                    <strong>{account.username}</strong>
                    <small>{account.account_type || "Facebook Page"} · ID {account.external_account_id_masked}</small>
                  </span>
                  <span className={styles.connectedBadge}>Active</span>
                </div>
                <button
                  className="table-action"
                  type="button"
                  disabled={busy}
                  onClick={() => subscribeFacebookFeed(account)}
                >
                  Subscribe feed events
                </button>
                <button
                  className="table-action"
                  type="button"
                  disabled={busy}
                  onClick={() => disconnectFacebook(account)}
                >
                  Disconnect
                </button>
              </article>
            ))}
          </div>
        </section>
      )}
    </section>
  );
}
