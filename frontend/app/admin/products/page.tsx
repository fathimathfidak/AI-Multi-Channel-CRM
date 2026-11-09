"use client";

import { FormEvent, useEffect, useState } from "react";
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

  async function publishToFacebook(productId: number) {
    if (publishingId) return;
    setError("");
    setNotice("");

    if (facebookAccounts.length > 0 && !selectedFacebookAccountId) {
      setError("Please select a target Facebook Page from the dropdown before publishing.");
      return;
    }

    setPublishingId(productId);
    try {
      const response = await fetch(
        `${apiUrl}/admin/products/${productId}/publish/facebook`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${sessionStorage.getItem("access_token")}`,
          },
          body: JSON.stringify({
            social_account_id: selectedFacebookAccountId,
          }),
        },
      );
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data.detail || "Unable to publish vehicle to Facebook.");
      }
      const pageName = facebookAccounts.find(
        (a) => a.social_account_id === selectedFacebookAccountId,
      )?.username;
      setNotice(
        pageName
          ? `Vehicle advertisement published to Facebook Page "${pageName}" successfully.`
          : "Vehicle advertisement published to Facebook successfully.",
      );
    } catch (publishError) {
      setError(
        publishError instanceof Error
          ? publishError.message
          : "Unable to publish vehicle to Facebook.",
      );
    } finally {
      setPublishingId(null);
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
                disabled={isLoadingFacebookAccounts || facebookAccounts.length === 0}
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
                  <th>Product Name</th>
                  <th>Category</th>
                  <th>Product Code</th>
                  <th>Description</th>
                  <th>Cost Price</th>
                  <th>Selling Price</th>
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
                      colSpan={11}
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

                      <td className="lead-name">
                        {product.product_name}
                      </td>

                      <td>
                        {product.category_title || "-"}
                      </td>

                      <td>
                        {product.product_code || "-"}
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
                          <button
                            type="button"
                            className="table-action"
                            disabled={isLoadingProduct}
                            onClick={() =>
                              editProduct(product.product_id)
                            }
                          >
                            Edit
                          </button>

                          <button
                            type="button"
                            className="table-action"
                            onClick={() =>
                              deleteProduct(product.product_id)
                            }
                          >
                            Delete
                          </button>

                          <button
                            type="button"
                            className="table-action"
                            disabled={publishingId === product.product_id}
                            title={
                              facebookAccounts.find(
                                (a) =>
                                  a.social_account_id ===
                                  selectedFacebookAccountId,
                              )
                                ? `Publish to ${facebookAccounts.find((a) => a.social_account_id === selectedFacebookAccountId)?.username}`
                                : "Publish to Facebook (Select Page above)"
                            }
                            onClick={() =>
                              publishToFacebook(product.product_id)
                            }
                          >
                            {publishingId === product.product_id
                              ? "Publishing..."
                              : "Publish to Facebook"}
                          </button>

                          <button
                            type="button"
                            className="table-action"
                            disabled={publishingInstagramId === product.product_id}
                            onClick={() =>
                              publishToInstagram(product.product_id)
                            }
                          >
                            {publishingInstagramId === product.product_id
                              ? "Publishing..."
                              : "Publish to Instagram"}
                          </button>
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