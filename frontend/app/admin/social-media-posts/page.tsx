"use client";

import { FormEvent, useEffect, useState } from "react";
import styles from "./page.module.css";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";
const platforms = ["Instagram", "Facebook", "YouTube"] as const;

type Platform = (typeof platforms)[number];
type ProductOption = { product_id: number; product_name: string };
type SocialPost = {
  social_post_id: number;
  product_id: number;
  product_name: string;
  platform: Platform;
  external_post_id: string;
  post_title: string | null;
  post_url: string | null;
  status: number;
};

function authHeaders() {
  return { Authorization: `Bearer ${sessionStorage.getItem("access_token")}` };
}

export default function AdminSocialMediaPosts() {
  const [posts, setPosts] = useState<SocialPost[] | null>(null);
  const [products, setProducts] = useState<ProductOption[]>([]);
  const [selectedPost, setSelectedPost] = useState<SocialPost | null>(null);
  const [isFormOpen, setIsFormOpen] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState("");
  const [formError, setFormError] = useState("");

  async function loadPosts() {
    const response = await fetch(`${apiUrl}/admin/social-media-posts`, {
      headers: authHeaders(),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || "Social media posts could not be loaded.");
    setPosts(data.social_media_posts as SocialPost[]);
  }

  async function loadProducts() {
    const response = await fetch(`${apiUrl}/admin/products`, {
      headers: authHeaders(),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || "Products could not be loaded.");
    setProducts((data.products as Array<{ product_id: number; product_name: string }>).map(
      ({ product_id, product_name }) => ({ product_id, product_name }),
    ));
  }

  useEffect(() => {
    Promise.all([loadPosts(), loadProducts()]).catch((loadError: unknown) => {
      setError(loadError instanceof Error ? loadError.message : "Social media posts could not be loaded.");
      setPosts([]);
    });
  }, []);

  function startCreate() {
    setSelectedPost(null);
    setFormError("");
    setIsFormOpen(true);
  }

  async function editPost(postId: number) {
    setError("");
    setFormError("");
    try {
      const response = await fetch(`${apiUrl}/admin/social-media-posts/${postId}`, {
        headers: authHeaders(),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || "Social media post could not be loaded.");
      setSelectedPost(data.social_media_post as SocialPost);
      setIsFormOpen(true);
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : "Social media post could not be loaded.");
    }
  }

  async function savePost(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isSaving) return;
    const form = new FormData(event.currentTarget);
    const payload = {
      product_id: Number(form.get("product_id")),
      platform: String(form.get("platform")),
      external_post_id: String(form.get("external_post_id") ?? "").trim(),
      post_title: String(form.get("post_title") ?? "").trim() || null,
      post_url: String(form.get("post_url") ?? "").trim() || null,
      status: Number(form.get("status")),
    };
    setIsSaving(true);
    setFormError("");
    try {
      const response = await fetch(
        selectedPost
          ? `${apiUrl}/admin/social-media-posts/${selectedPost.social_post_id}`
          : `${apiUrl}/admin/social-media-posts`,
        {
          method: selectedPost ? "PUT" : "POST",
          headers: { ...authHeaders(), "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        },
      );
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || "Social media post could not be saved.");
      setIsFormOpen(false);
      setSelectedPost(null);
      await loadPosts();
      setError("");
    } catch (saveError) {
      setFormError(saveError instanceof Error ? saveError.message : "Social media post could not be saved.");
    } finally {
      setIsSaving(false);
    }
  }

  async function deletePost(post: SocialPost) {
    if (!window.confirm(`Delete the ${post.platform} post ${post.external_post_id}?`)) return;
    try {
      const response = await fetch(
        `${apiUrl}/admin/social-media-posts/${post.social_post_id}`,
        { method: "DELETE", headers: authHeaders() },
      );
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || "Social media post could not be deleted.");
      await loadPosts();
      setError("");
    } catch (deleteError) {
      setError(deleteError instanceof Error ? deleteError.message : "Social media post could not be deleted.");
    }
  }

  if (posts === null && !error) return <main className="loading-screen">Loading social media posts...</main>;

  return (
    <section className={`leads-content ${styles.page}`}>
      {!isFormOpen && <>
        <div className="leads-header">
          <div>
            <p className="eyebrow">Admin workspace</p>
            <h1>Social Media Posts</h1>
          </div>
          <button className="submit-button" type="button" onClick={startCreate}>+ Add Social Media Post</button>
        </div>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className={`leads-table-wrap ${styles.tableWrap}`} role="region" aria-label="Social Media Posts table">
          <table className={`leads-table ${styles.table}`}>
            <thead>
              <tr><th>Product</th><th>Platform</th><th>Post ID</th><th>Post Title</th><th>Post URL</th><th>Status</th><th>Actions</th></tr>
            </thead>
            <tbody>
              {posts?.length === 0 ? (
                <tr><td colSpan={7} className={styles.empty}>No social media posts available.</td></tr>
              ) : posts?.map((post) => (
                <tr key={post.social_post_id}>
                  <td className={styles.productCell}>{post.product_name}</td>
                  <td>{post.platform}</td>
                  <td className={styles.postId}>{post.external_post_id}</td>
                  <td className={styles.titleCell}>{post.post_title || "-"}</td>
                  <td className={styles.urlCell}>{post.post_url ? <a href={post.post_url} target="_blank" rel="noreferrer">{post.post_url}</a> : "-"}</td>
                  <td><span className={`customer-status customer-status-${post.status}`}>{post.status === 1 ? "ACTIVE" : "INACTIVE"}</span></td>
                  <td>
                    <div className={styles.actions}>
                      <button type="button" className={styles.iconButton} onClick={() => editPost(post.social_post_id)} aria-label={`Edit ${post.platform} post ${post.external_post_id}`} title="Edit post">
                        <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                          <path d="M12 20h9" />
                          <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L8 18l-4 1 1-4Z" />
                        </svg>
                      </button>
                      <button type="button" className={styles.iconButton} onClick={() => deletePost(post)} aria-label={`Delete ${post.platform} post ${post.external_post_id}`} title="Delete post">
                        <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                          <path d="M3 6h18" />
                          <path d="M8 6V4h8v2" />
                          <path d="m19 6-1 14H6L5 6" />
                          <path d="M10 11v5M14 11v5" />
                        </svg>
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </>}

      {isFormOpen && (
        <form className={styles.form} onSubmit={savePost}>
          <div className={styles.formHeading}>
            <div>
              <p className="eyebrow">Admin workspace</p>
              <h2>{selectedPost ? "Edit Social Media Post" : "Add Social Media Post"}</h2>
            </div>
            <button className={styles.closeButton} type="button" aria-label="Close form" onClick={() => { setIsFormOpen(false); setSelectedPost(null); }}>×</button>
          </div>
          <div className={styles.fields}>
            <label className={styles.field}>Platform
              <select name="platform" defaultValue={selectedPost?.platform ?? "Instagram"} required>
                {platforms.map((platform) => <option key={platform} value={platform}>{platform}</option>)}
              </select>
            </label>
            <label className={styles.field}>Product
              <select name="product_id" defaultValue={String(selectedPost?.product_id ?? "")} required>
                <option value="">Select a product</option>
                {products.map((product) => <option key={product.product_id} value={String(product.product_id)}>{product.product_name}</option>)}
              </select>
            </label>
            <label className={styles.field}>Post ID
              <input name="external_post_id" maxLength={255} defaultValue={selectedPost?.external_post_id ?? ""} required />
            </label>
            <label className={styles.field}>Post Title
              <input name="post_title" maxLength={255} defaultValue={selectedPost?.post_title ?? ""} />
            </label>
            <label className={`${styles.field} ${styles.wide}`}>Post URL
              <input name="post_url" type="url" defaultValue={selectedPost?.post_url ?? ""} />
            </label>
            <label className={styles.field}>Status
              <select name="status" defaultValue={String(selectedPost?.status ?? 1)}>
                <option value="1">Active</option>
                <option value="2">Inactive</option>
              </select>
            </label>
          </div>
          {formError && <p className="form-error" role="alert">{formError}</p>}
          <div className={styles.formActions}>
            <button className="table-action" type="button" disabled={isSaving} onClick={() => { setIsFormOpen(false); setSelectedPost(null); }}>Cancel</button>
            <button className="submit-button" type="submit" disabled={isSaving}>{isSaving ? "Saving..." : selectedPost ? "Save Changes" : "Add Social Media Post"}</button>
          </div>
        </form>
      )}
    </section>
  );
}