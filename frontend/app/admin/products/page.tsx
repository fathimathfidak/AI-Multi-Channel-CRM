"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import styles from "./page.module.css";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";

type Product = {
  product_id: number;
  product_name: string;
  product_code: string | null;
  product_description: string | null;
  image_path: string | null;
  cost_price: string | null;
  selling_price: string | null;
  tax_percentage: string | null;
  discount_percentage: string | null;
  status: number;
  category_id: number | null;
  category_title: string | null;
};

type ProductCategory = {
  category_id: number;
  title: string;
};

type FacebookAccount = {
  social_account_id: number;
  platform: string;
  external_account_id_masked: string;
  username: string;
  account_type: string | null;
  status: number;
};

type SocialMediaPost = {
  product_id: number;
  platform: string;
  external_post_id: string;
  status: number;
};

export default function AdminProducts() {
  const [products, setProducts] = useState<Product[] | null>(null);
  const [categories, setCategories] = useState<ProductCategory[]>([]);
  const [selectedCategoryId, setSelectedCategoryId] = useState("");
  const [facebookAccounts, setFacebookAccounts] = useState<FacebookAccount[]>([]);
  const [selectedFacebookAccountId, setSelectedFacebookAccountId] = useState<number | null>(null);
  const [isLoadingFacebookAccounts, setIsLoadingFacebookAccounts] = useState(false);
  const [error, setError] = useState("");
  const [formError, setFormError] = useState("");
  const [isFormOpen, setIsFormOpen] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [selectedProduct, setSelectedProduct] = useState<Product | null>(null);
  const [isLoadingProduct, setIsLoadingProduct] = useState(false);
  const [notice, setNotice] = useState("");
  const [publishingId, setPublishingId] = useState<number | null>(null);
  const [publishingInstagramId, setPublishingInstagramId] = useState<number | null>(null);
  const [publishedMapping, setPublishedMapping] = useState<SocialMediaPost | null>(null);
  const publishingFacebookRef = useRef(false);

  async function loadFacebookAccounts() {
    setIsLoadingFacebookAccounts(true);
    try {
      const response = await fetch(`${apiUrl}/admin/settings/integrations/facebook`, {
        headers: {
          Authorization: `Bearer ${sessionStorage.getItem("access_token")}`,
        },
      });
      if (response.ok) {
        const data = await response.json();
        const accounts: FacebookAccount[] = data.accounts || [];
        setFacebookAccounts(accounts);
        if (accounts.length > 0) {
          const savedId =
            typeof window !== "undefined"
              ? localStorage.getItem("fyntric_selected_facebook_account_id")
              : null;
          const found = accounts.find((a) => String(a.social_account_id) === savedId);
          if (found) {
            setSelectedFacebookAccountId(found.social_account_id);
          } else {
            const autoDemo = accounts.find((a) =>
              a.username.toLowerCase().includes("auto demo lab"),
            );
            if (autoDemo) {
              setSelectedFacebookAccountId(autoDemo.social_account_id);
            } else {
              setSelectedFacebookAccountId(accounts[0].social_account_id);
            }
          }
        }
      }
    } catch {
      // Keep empty if offline
    } finally {
      setIsLoadingFacebookAccounts(false);
    }
  }

  function handleFacebookAccountChange(value: string) {
    if (!value) {
      setSelectedFacebookAccountId(null);
      if (typeof window !== "undefined") {
        localStorage.removeItem("fyntric_selected_facebook_account_id");
      }
    } else {
      const id = Number(value);
      setSelectedFacebookAccountId(id);
      if (typeof window !== "undefined") {
        localStorage.setItem("fyntric_selected_facebook_account_id", String(id));
      }
    }
  }

  async function refreshSocialMediaPosts(): Promise<SocialMediaPost[]> {
    const response = await fetch(`${apiUrl}/admin/social-media-posts`, {
      headers: {
        Authorization: `Bearer ${sessionStorage.getItem("access_token")}`,
      },
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.detail || "Social Media Posts could not be refreshed.");
    }
    if (!Array.isArray(data.social_media_posts)) {
      throw new Error("Social Media Posts response was invalid.");
    }
    return data.social_media_posts as SocialMediaPost[];
  }

  async function publishToFacebook(product: Product) {
    if (publishingFacebookRef.current) return;
    setError("");
    setNotice("");
    setPublishedMapping(null);

    const selectedPage = facebookAccounts.find(
      (account) => account.social_account_id === selectedFacebookAccountId,
    );
    if (!selectedPage) {
      setError("Please select a target Facebook Page from the dropdown before publishing.");
      return;
    }

    if (product.status !== 1 || !product.image_path) {
      setError("Only active products with an image can be published to Facebook.");
      return;
    }

    if (!window.confirm(
      `Publish "${product.product_name}" to Facebook Page "${selectedPage.username}"? This will create a public post.`,
    )) {
      return;
    }

    publishingFacebookRef.current = true;
    setPublishingId(product.product_id);
    try {
      const response = await fetch(
        `${apiUrl}/admin/products/${product.product_id}/publish/facebook`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${sessionStorage.getItem("access_token")}`,
          },
          body: JSON.stringify({
            social_account_id: selectedPage.social_account_id,
          }),
        },
      );
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data.detail || "Unable to publish vehicle to Facebook.");
      }
      setNotice(`"${product.product_name}" was published to Facebook Page "${selectedPage.username}".`);

      try {
        const posts = await refreshSocialMediaPosts();
        const mapping = posts.find(
          (post) =>
            post.product_id === product.product_id
            && post.platform === "Facebook"
            && post.status === 1
            && post.external_post_id === data.external_post_id,
        );
        if (!mapping) {
          setError("The post was published, but its ACTIVE Social Media Posts mapping could not be confirmed.");
          return;
        }
        setPublishedMapping(mapping);
      } catch (refreshError) {
        const message = refreshError instanceof Error
          ? refreshError.message
          : "Social Media Posts could not be refreshed.";
        setError(`The post was published, but ${message}`);
      }
    } catch (publishError) {
      setError(
        publishError instanceof Error
          ? publishError.message
          : "Unable to publish vehicle to Facebook.",
      );
    } finally {
      setPublishingId(null);
      publishingFacebookRef.current = false;
    }
  }

  async function publishToInstagram(productId: number) {
    if (publishingInstagramId) return;
    setPublishingInstagramId(productId);
    setError("");
    setNotice("");
    try {
      const response = await fetch(
        `${apiUrl}/admin/products/${productId}/publish/instagram`,
        {
          method: "POST",
          headers: {
            Authorization: `Bearer ${sessionStorage.getItem("access_token")}`,
          },
        },
      );
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data.detail || "Unable to publish vehicle to Instagram.");
      }
      setNotice("Vehicle advertisement published to Instagram successfully.");
    } catch (publishError) {
      setError(
        publishError instanceof Error
          ? publishError.message
          : "Unable to publish vehicle to Instagram.",
      );
    } finally {
      setPublishingInstagramId(null);
    }
  }

  async function loadProducts() {
    const response = await fetch(`${apiUrl}/admin/products`, {
      headers: {
        Authorization: `Bearer ${sessionStorage.getItem("access_token")}`,
      },
    });

    if (!response.ok) {
      throw new Error("The products could not be loaded.");
    }

    const data = (await response.json()) as { products: Product[] };
    setProducts(data.products);
    setError("");
  }

  async function loadCategories() {
    const response = await fetch(`${apiUrl}/admin/product-categories`, {
      headers: {
        Authorization: `Bearer ${sessionStorage.getItem("access_token")}`,
      },
    });

    if (!response.ok) {
      throw new Error("Product categories could not be loaded.");
    }

    const data = (await response.json()) as {
      categories: ProductCategory[];
    };

    setCategories(data.categories);
  }

  useEffect(() => {
    loadProducts().catch(() =>
      setError("The products could not be loaded. Please try again."),
    );

    loadCategories().catch(() =>
      setError("Product categories could not be loaded. Please try again."),
    );

    loadFacebookAccounts().catch(() => {});
  }, []);

  async function createProduct(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    if (isSaving) return;

    const form = event.currentTarget;

    setFormError("");
    setIsSaving(true);

    try {
      const response = await fetch(
        selectedProduct
          ? `${apiUrl}/admin/products/${selectedProduct.product_id}`
          : `${apiUrl}/admin/products`,
        {
          method: selectedProduct ? "PUT" : "POST",
          headers: {
            Authorization: `Bearer ${sessionStorage.getItem("access_token")}`,
          },
          body: new FormData(form),
        },
      );

      const data = await response.json().catch(() => ({}));

      if (!response.ok) {
        throw new Error(
          data.detail || "The product could not be saved.",
        );
      }

      setIsFormOpen(false);
      setSelectedProduct(null);

      try {
        await loadProducts();
      } catch {
        setError("The products could not be loaded.");
      }
    } catch (saveError) {
      setFormError(
        saveError instanceof Error
          ? saveError.message
          : "The product could not be saved.",
      );
    } finally {
      setIsSaving(false);
    }
  }

  async function editProduct(productId: number) {
    setFormError("");
    setIsLoadingProduct(true);

    try {
      const response = await fetch(
        `${apiUrl}/admin/products/${productId}`,
        {
          headers: {
            Authorization: `Bearer ${sessionStorage.getItem("access_token")}`,
          },
        },
      );

      const data = await response.json().catch(() => ({}));

      if (!response.ok) {
        throw new Error(
          data.detail || "The product could not be loaded.",
        );
      }

      setSelectedProduct(data.product as Product);
      setSelectedCategoryId(
        String(data.product.category_id ?? ""),
      );
      setIsFormOpen(true);
    } catch (loadError) {
      setError(
        loadError instanceof Error
          ? loadError.message
          : "The product could not be loaded.",
      );
    } finally {
      setIsLoadingProduct(false);
    }
  }

  async function deleteProduct(productId: number) {
    if (
      !window.confirm(
        "Delete this product? This action cannot be undone.",
      )
    ) {
      return;
    }

    setError("");

    try {
      const response = await fetch(
        `${apiUrl}/admin/products/${productId}`,
        {
          method: "DELETE",
          headers: {
            Authorization: `Bearer ${sessionStorage.getItem("access_token")}`,
          },
        },
      );

      const data = await response.json().catch(() => ({}));

      if (!response.ok) {
        throw new Error(
          data.detail || "The product could not be deleted.",
        );
      }

      await loadProducts();
    } catch (deleteError) {
      setError(
        deleteError instanceof Error
          ? deleteError.message
          : "The product could not be deleted.",
      );
    }
  }

  if (products === null && !error) {
    return (
      <main className="loading-screen">
        Loading products...
      </main>
    );
  }

  return (
    <section className={`leads-content ${styles.page}`}>
      {!isFormOpen && (
        <>
          <div className="leads-header">
            <div>
              <p className="eyebrow">Admin workspace</p>
              <h1>Products</h1>
            </div>

            <button
              className="submit-button"
              type="button"
              onClick={() => {
                setFormError("");
                setSelectedProduct(null);
                setSelectedCategoryId("");
                setIsFormOpen(true);
              }}
            >
              + Add Product
            </button>
          </div>

          {error && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}

          {notice && (
            <p className="success-message" role="status">
              {notice}
              {publishedMapping && (
                <> Active Social Media Post mapping refreshed (Post ID: {publishedMapping.external_post_id}).</>
              )}
            </p>
          )}

          <div className={styles.facebookPageBar}>
            <div className={styles.facebookPageSelector}>
              <label htmlFor="facebook-page-select" className={styles.selectorLabel}>
                <span className={styles.facebookBadgeIcon}>f</span> Target Facebook Page:
              </label>
              <select
                id="facebook-page-select"
                className={styles.selectorDropdown}
                value={selectedFacebookAccountId !== null ? String(selectedFacebookAccountId) : ""}
                onChange={(e) => handleFacebookAccountChange(e.target.value)}
                disabled={isLoadingFacebookAccounts || facebookAccounts.length === 0 || publishingId !== null}
              >
                {facebookAccounts.length === 0 ? (
                  <option value="">No connected Facebook Pages (visit Settings &gt; Integrations)</option>
                ) : (
                  <>
                    <option value="">-- Choose target Facebook Page --</option>
                    {facebookAccounts.map((account) => (
                      <option
                        key={account.social_account_id}
                        value={String(account.social_account_id)}
                      >
                        {account.username} ({account.account_type || "Page"} · {account.external_account_id_masked})
                      </option>
                    ))}
                  </>
                )}
              </select>
            </div>
            {selectedFacebookAccountId && (
              <span className={styles.selectedPagePill}>
                Destination: <strong>{facebookAccounts.find((a) => a.social_account_id === selectedFacebookAccountId)?.username}</strong>
              </span>
            )}
          </div>

          <div
            className={`leads-table-wrap ${styles.tableWrap}`}
          >
            <table
              className={`leads-table ${styles.table}`}
            >
              <thead>
                <tr>
                  <th>Image</th>
                  <th>Product</th>
                  <th>Description</th>
                  <th>Cost Price</th>
                  <th>Sale Price</th>
                  <th>Tax</th>
                  <th>Discount</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>

              <tbody>
                {products?.length === 0 ? (
                  <tr>
                    <td
                      colSpan={9}
                      className={styles.empty}
                    >
                      No products available.
                    </td>
                  </tr>
                ) : (
                  products?.map((product) => (
                    <tr key={product.product_id}>
                      <td>
                        {product.image_path ? (
                          <img
                            className={styles.productImage}
                            src={`${apiUrl}${product.image_path}`}
                            alt={product.product_name}
                          />
                        ) : (
                          <span
                            className={styles.imagePlaceholder}
                          >
                            No image
                          </span>
                        )}
                      </td>

                      <td className={styles.productCell}>
                        <strong className={styles.productName}>
                          {product.product_name}
                        </strong>
                        <span>Code: {product.product_code || "-"}</span>
                        <span>Category: {product.category_title || "-"}</span>
                      </td>

                      <td className={styles.description}>
                        {product.product_description || "-"}
                      </td>

                      <td>
                        {product.cost_price
                          ? Number(product.cost_price).toFixed(2)
                          : "-"}
                      </td>

                      <td>
                        {product.selling_price
                          ? Number(product.selling_price).toFixed(2)
                          : "-"}
                      </td>

                      <td>
                        {product.tax_percentage
                          ? `${product.tax_percentage}%`
                          : "-"}
                      </td>

                      <td>
                        {product.discount_percentage
                          ? `${product.discount_percentage}%`
                          : "-"}
                      </td>

                      <td>
                        <span
                          className={`customer-status customer-status-${product.status}`}
                        >
                          {product.status === 1
                            ? "ACTIVE"
                            : "INACTIVE"}
                        </span>
                      </td>

                      <td className={styles.actionsCell}>
                        <div className={styles.actions}>
                          {product.status === 1 && product.image_path && (
                            <button
                              className={styles.publishButton}
                              type="button"
                              disabled={
                                publishingId !== null
                                || isLoadingFacebookAccounts
                                || selectedFacebookAccountId === null
                              }
                              onClick={() => publishToFacebook(product)}
                            >
                              <svg aria-hidden="true" viewBox="0 0 24 24" fill="currentColor">
                                <path d="M13.7 22v-8h2.7l.4-3.1h-3.1V8.8c0-.9.3-1.5 1.6-1.5h1.7V4.5c-.3 0-1.3-.1-2.5-.1-2.5 0-4.2 1.5-4.2 4.3v2.2H7.6V14h2.7v8h3.4Z" />
                              </svg>
                              <span>{publishingId === product.product_id ? "Publishing..." : "Publish"}</span>
                            </button>
                          )}
                          <div className={styles.rowActions}>
                            <button
                              type="button"
                              className={styles.iconButton}
                              disabled={isLoadingProduct}
                              onClick={() =>
                                editProduct(product.product_id)
                              }
                              aria-label={`Edit ${product.product_name}`}
                              title="Edit product"
                            >
                              <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                                <path d="M12 20h9" />
                                <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L8 18l-4 1 1-4Z" />
                              </svg>
                            </button>

                            <button
                              type="button"
                              className={styles.iconButton}
                              onClick={() =>
                                deleteProduct(product.product_id)
                              }
                              aria-label={`Delete ${product.product_name}`}
                              title="Delete product"
                            >
                              <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                                <path d="M3 6h18" />
                                <path d="M8 6V4h8v2" />
                                <path d="m19 6-1 14H6L5 6" />
                                <path d="M10 11v5M14 11v5" />
                              </svg>
                            </button>
                          </div>
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </>
      )}

      {isFormOpen && (
        <form
          className={styles.form}
          onSubmit={createProduct}
        >
          <div className={styles.formHeading}>
            <div>
              <h2>
                {selectedProduct
                  ? "Edit Product"
                  : "Add Product"}
              </h2>

              <p>
                Enter the product details and upload its image.
              </p>
            </div>

            <button
              className={styles.closeButton}
              type="button"
              aria-label="Close form"
              onClick={() => {
                setIsFormOpen(false);
                setSelectedProduct(null);
              }}
            >
              ×
            </button>
          </div>

          <div className={styles.fields}>
            <label className={styles.field}>
              Category *

              <select
                name="category_id"
                value={selectedCategoryId}
                onChange={(event) =>
                  setSelectedCategoryId(event.target.value)
                }
                required={!selectedProduct}
              >
                <option value="">
                  Select Category
                </option>

                {selectedProduct?.category_id !== null &&
                  selectedProduct?.category_id !== undefined &&
                  !categories.some(
                    (category) =>
                      category.category_id ===
                      selectedProduct.category_id,
                  ) && (
                    <option
                      value={String(
                        selectedProduct.category_id,
                      )}
                      disabled
                    >
                      {selectedProduct.category_title ||
                        "Current inactive category"}
                    </option>
                  )}

                {categories.map((category) => (
                  <option
                    key={category.category_id}
                    value={String(category.category_id)}
                  >
                    {category.title}
                  </option>
                ))}
              </select>
            </label>

            <label className={styles.field}>
              Product Name

              <input
                name="product_name"
                type="text"
                maxLength={255}
                defaultValue={
                  selectedProduct?.product_name ?? ""
                }
                required
              />
            </label>

            <label className={styles.field}>
              Product Code

              <input
                name="product_code"
                type="text"
                maxLength={100}
                defaultValue={
                  selectedProduct?.product_code ?? ""
                }
              />
            </label>

            <label
              className={`${styles.field} ${styles.wide}`}
            >
              Product Description

              <textarea
                name="product_description"
                rows={3}
                defaultValue={
                  selectedProduct?.product_description ?? ""
                }
              />
            </label>

            <label
              className={`${styles.field} ${styles.wide}`}
            >
              Product Image

              <input
                name="image"
                type="file"
                accept="image/jpeg,image/png,image/gif,image/webp"
                required={!selectedProduct}
              />

              {selectedProduct?.image_path && (
                <span className={styles.currentImage}>
                  Current image:
                  <img
                    src={`${apiUrl}${selectedProduct.image_path}`}
                    alt={selectedProduct.product_name}
                  />
                </span>
              )}

              <span className={styles.help}>
                JPEG, PNG, GIF, or WebP. Maximum 5 MB.
              </span>
            </label>

            <label className={styles.field}>
              Cost Price

              <input
                name="cost_price"
                type="number"
                min="0"
                step="0.01"
                defaultValue={
                  selectedProduct?.cost_price ?? ""
                }
              />
            </label>

            <label className={styles.field}>
              Selling Price

              <input
                name="selling_price"
                type="number"
                min="0"
                step="0.01"
                defaultValue={
                  selectedProduct?.selling_price ?? ""
                }
              />
            </label>

            <label className={styles.field}>
              Tax Percentage

              <input
                name="tax_percentage"
                type="number"
                min="0"
                max="100"
                step="0.01"
                defaultValue={
                  selectedProduct?.tax_percentage ?? ""
                }
              />
            </label>

            <label className={styles.field}>
              Discount Percentage

              <input
                name="discount_percentage"
                type="number"
                min="0"
                max="100"
                step="0.01"
                defaultValue={
                  selectedProduct?.discount_percentage ?? ""
                }
              />
            </label>

            <label className={styles.field}>
              Status

              <select
                name="status"
                defaultValue={String(
                  selectedProduct?.status ?? 1,
                )}
              >
                <option value="1">Active</option>
                <option value="2">Inactive</option>
              </select>
            </label>
          </div>

          {formError && (
            <p className="form-error" role="alert">
              {formError}
            </p>
          )}

          <div className={styles.formActions}>
            <button
              className="table-action"
              type="button"
              disabled={isSaving}
              onClick={() => {
                setIsFormOpen(false);
                setSelectedProduct(null);
              }}
            >
              Cancel
            </button>

            <button
              className="submit-button"
              type="submit"
              disabled={isSaving}
            >
              {isSaving
                ? "Saving..."
                : selectedProduct
                  ? "Save Changes"
                  : "Add Product"}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}