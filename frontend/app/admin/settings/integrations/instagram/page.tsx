"use client";

import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import styles from "./page.module.css";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";

type InstagramAccount = {
  social_account_id: number;
  platform: "Instagram";
  external_account_id_masked: string;
  username: string;
  account_type: string;
  token_expires_at: string;
  granted_scopes: string;
  status: number;
};
type Product = { product_id: number; product_name: string };
type InstagramMedia = {
  media_id: string;
  media_type: string | null;
  permalink: string | null;
  timestamp: string | null;
  caption: string | null;
  mapped_product_id: number | null;
  mapped_product_name: string | null;
};

function authHeaders() {
  return { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` };
}

export default function InstagramIntegrationPage() {
  const searchParams = useSearchParams();
  const [accounts, setAccounts] = useState<InstagramAccount[]>([]);
  const [products, setProducts] = useState<Product[]>([]);
  const [media, setMedia] = useState<InstagramMedia[]>([]);
  const [selectedAccountId, setSelectedAccountId] = useState<number | null>(null);
  const [nextAfter, setNextAfter] = useState<string | null>(null);
  const [productChoices, setProductChoices] = useState<Record<string, string>>({});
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
    if (!response.ok) throw new Error(data.detail || "Instagram request failed.");
    return data;
  }, []);

  const loadAccountsAndProducts = useCallback(async () => {
    const [status, productData] = await Promise.all([
      requestJson("/admin/settings/integrations/instagram"),
      requestJson("/admin/products"),
    ]);
    const connected = status.accounts as InstagramAccount[];
    setAccounts(connected);
    setProducts((productData.products as Product[]).map(({ product_id, product_name }) => ({
      product_id, product_name,
    })));
    setSelectedAccountId((current) => (
      current && connected.some((account) => account.social_account_id === current)
        ? current
        : connected[0]?.social_account_id ?? null
    ));
  }, [requestJson]);

  const loadMedia = useCallback(async (accountId: number, after?: string | null) => {
    const query = new URLSearchParams({ social_account_id: String(accountId) });
    if (after) query.set("after", after);
    const data = await requestJson(`/admin/settings/integrations/instagram/media?${query}`);
    setMedia((current) => after ? [...current, ...data.media] : data.media);
    setNextAfter(data.next_after ?? null);
  }, [requestJson]);

  useEffect(() => {
    const outcome = searchParams.get("instagram");
    if (outcome === "connected") setNotice("Instagram account connected.");
    if (outcome === "denied") setError("Instagram authorization was declined.");
    if (outcome === "account_in_use") setError("This Instagram account is already connected by another administrator.");
    if (outcome === "failed") setError("Instagram connection could not be completed. Try again.");
    loadAccountsAndProducts()
      .catch((loadError: unknown) => setError(loadError instanceof Error ? loadError.message : "Unable to load Instagram integration."))
      .finally(() => setLoading(false));
  }, [loadAccountsAndProducts, searchParams]);

  useEffect(() => {
    if (!selectedAccountId) {
      setMedia([]);
      setNextAfter(null);
      return;
    }
    loadMedia(selectedAccountId).catch((loadError: unknown) => {
      setError(loadError instanceof Error ? loadError.message : "Unable to load Instagram media.");
    });
  }, [selectedAccountId, loadMedia]);

  async function connectInstagram() {
    setBusy(true);
    setError("");
    try {
      const data = await requestJson("/admin/settings/integrations/instagram/connect");
      window.location.assign(data.authorization_url as string);
    } catch (connectError) {
      setError(connectError instanceof Error ? connectError.message : "Unable to start Instagram connection.");
      setBusy(false);
    }
  }

  async function subscribeInstagramComments(account: InstagramAccount) {
    setBusy(true);
    setError("");
    try {
      await requestJson(
        `/admin/settings/integrations/instagram/${account.social_account_id}/subscribe-comments`,
        { method: "POST" },
      );
      setNotice(`Comment events subscribed for @${account.username}.`);
    } catch (subscriptionError) {
      setError(subscriptionError instanceof Error ? subscriptionError.message : "Unable to subscribe Instagram comment events.");
    } finally {
      setBusy(false);
    }
  }

  async function disconnectInstagram(account: InstagramAccount) {
    if (!window.confirm(`Disconnect @${account.username}? Existing Product mappings will remain.`)) return;
    setBusy(true);
    setError("");
    try {
      await requestJson(`/admin/settings/integrations/instagram/${account.social_account_id}/disconnect`, { method: "POST" });
      await loadAccountsAndProducts();
      setNotice(`@${account.username} disconnected.`);
    } catch (disconnectError) {
      setError(disconnectError instanceof Error ? disconnectError.message : "Unable to disconnect Instagram.");
    } finally {
      setBusy(false);
    }
  }

  async function mapMedia(item: InstagramMedia) {
    if (!selectedAccountId) return;
    const productId = Number(productChoices[item.media_id] ?? item.mapped_product_id);
    if (!productId) {
      setError("Select a Product before mapping this Instagram post.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await requestJson(`/admin/settings/integrations/instagram/media/${encodeURIComponent(item.media_id)}/map`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ social_account_id: selectedAccountId, product_id: productId }),
      });
      await loadMedia(selectedAccountId);
      setNotice("Instagram post mapped to Product.");
    } catch (mapError) {
      setError(mapError instanceof Error ? mapError.message : "Unable to map Instagram post.");
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <main className="loading-screen">Loading Instagram integration...</main>;

  return (
    <section className={`dashboard-content ${styles.page}`}>
      <p className="eyebrow">Admin workspace / Settings / Integrations</p>
      <nav className={styles.tabNav} aria-label="Integrations navigation">
        <Link href="/admin/settings/integrations/instagram" className={styles.activeTab}>Instagram</Link>
        <Link href="/admin/settings/integrations/facebook">Facebook</Link>
      </nav>
      <div className={styles.header}>
        <div><h1>Instagram Integration</h1><p className={styles.intro}>Connect an Instagram Professional account and map its existing media to CRM Products.</p></div>
        <button className="submit-button" type="button" disabled={busy} onClick={connectInstagram}>
          {accounts.length ? "Reconnect Instagram" : "Connect Instagram"}
        </button>
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}
      {notice && <p className="success-message" role="status">{notice}</p>}

      {accounts.length === 0 ? (
        <section className={styles.emptyState}>
          <h2>Instagram is not connected</h2>
          <p>Connect an Instagram Business or Creator account to retrieve its media.</p>
        </section>
      ) : <>
        <section className={styles.accountSection}>
          <div className={styles.accountHeader}>
            <div><h2>Connected accounts</h2><p>Tokens are stored securely and are never shown here.</p></div>
          </div>
          <div className={styles.accountList}>
            {accounts.map((account) => (
              <article className={`${styles.accountRow} ${selectedAccountId === account.social_account_id ? styles.accountSelected : ""}`} key={account.social_account_id}>
                <button className={styles.accountSelect} type="button" onClick={() => setSelectedAccountId(account.social_account_id)}>
                  <span className={styles.accountGlyph} aria-hidden="true">IG</span>
                  <span><strong>@{account.username}</strong><small>{account.account_type} · ID {account.external_account_id_masked}</small></span>
                  <span className={styles.connectedBadge}>Connected</span>
                </button>
                <button className="table-action" type="button" disabled={busy} onClick={() => subscribeInstagramComments(account)}>Subscribe comment events</button>
                <button className="table-action" type="button" disabled={busy} onClick={() => disconnectInstagram(account)}>Disconnect</button>
              </article>
            ))}
          </div>
        </section>

        <section className={styles.mediaSection}>
          <div className={styles.accountHeader}>
            <div><h2>Instagram media</h2><p>Select a Product to create or update its CRM post mapping.</p></div>
            <button className="table-action" type="button" disabled={busy || !selectedAccountId} onClick={() => selectedAccountId && loadMedia(selectedAccountId).catch((e: unknown) => setError(e instanceof Error ? e.message : "Unable to refresh media."))}>Refresh</button>
          </div>
          <div className={styles.mediaList}>
            {media.length === 0 ? <p className={styles.noMedia}>No media returned for this account.</p> : media.map((item) => (
              <article className={styles.mediaRow} key={item.media_id}>
                <div className={styles.mediaInfo}>
                  <strong>{item.media_type || "Instagram media"}</strong>
                  <span>Media ID {item.media_id}</span>
                  <span>{item.timestamp ? new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata" }).format(new Date(item.timestamp)) : "Date unavailable"}</span>
                  {item.caption && <p>{item.caption}</p>}
                  {item.permalink && <a href={item.permalink} target="_blank" rel="noreferrer">Open on Instagram</a>}
                </div>
                <div className={styles.mapping}>
                  <label>Product
                    <select
                      value={productChoices[item.media_id] ?? String(item.mapped_product_id ?? "")}
                      onChange={(event) => setProductChoices((current) => ({ ...current, [item.media_id]: event.target.value }))}
                    >
                      <option value="">Select a Product</option>
                      {products.map((product) => <option key={product.product_id} value={String(product.product_id)}>{product.product_name}</option>)}
                    </select>
                  </label>
                  <span className={item.mapped_product_id ? styles.mapped : styles.unmapped}>{item.mapped_product_id ? `Mapped: ${item.mapped_product_name}` : "Not mapped"}</span>
                  <button className="submit-button" type="button" disabled={busy || !productChoices[item.media_id] && !item.mapped_product_id} onClick={() => mapMedia(item)}>{item.mapped_product_id ? "Update mapping" : "Map to Product"}</button>
                </div>
              </article>
            ))}
          </div>
          {nextAfter && selectedAccountId && <div className={styles.loadMore}><button className="table-action" type="button" disabled={busy} onClick={() => loadMedia(selectedAccountId, nextAfter).catch((e: unknown) => setError(e instanceof Error ? e.message : "Unable to load more media."))}>Load more media</button></div>}
        </section>
      </>}
    </section>
  );
}