"use client";

import { Suspense, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import AdminLayout from "../admin/layout";
import {
  formatISTDateTime,
  parseApiDateTime,
  TimestampMetadata,
} from "../../lib/dateTime";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8001";

interface Review {
  id: number;
  user_id: number;
  review_id: string;
  reviewer_name: string;
  reviewer_photo_url: string | null;
  star_rating: number;
  comment: string | null;
  review_created_at: string | null;
  synced_at: string;
  timestamp_metadata?: TimestampMetadata;
}

interface ReviewsResponse {
  reviews: Review[];
  total: number;
}

function StarIcon({ filled, half }: { filled: boolean; half?: boolean }) {
  if (half) {
    return (
      <svg
        width={16}
        height={16}
        className="w-4 h-4 text-amber-400 shrink-0 inline-block"
        style={{ width: 16, height: 16, minWidth: 16, maxWidth: 16 }}
        viewBox="0 0 24 24"
        fill="currentColor"
        aria-hidden="true"
      >
        <defs>
          <linearGradient id="halfStarGradLight">
            <stop offset="50%" stopColor="#f59e0b" />
            <stop offset="50%" stopColor="#e2e8f0" stopOpacity="1" />
          </linearGradient>
        </defs>
        <path
          fill="url(#halfStarGradLight)"
          d="M12 17.27L18.18 21l-1.64-7.03L22 9.24l-7.19-.61L12 2 9.19 8.63 2 9.24l5.46 4.73L5.82 21z"
        />
      </svg>
    );
  }
  return (
    <svg
      width={16}
      height={16}
      className={`w-4 h-4 shrink-0 inline-block ${filled ? "text-amber-400" : "text-slate-200"}`}
      style={{ width: 16, height: 16, minWidth: 16, maxWidth: 16 }}
      viewBox="0 0 24 24"
      fill={filled ? "#f59e0b" : "#e2e8f0"}
      stroke={filled ? "#d97706" : "#cbd5e1"}
      strokeWidth="0.8"
      aria-hidden="true"
    >
      <path d="M12 17.27L18.18 21l-1.64-7.03L22 9.24l-7.19-.61L12 2 9.19 8.63 2 9.24l5.46 4.73L5.82 21z" />
    </svg>
  );
}

function StarRating({ rating }: { rating: number }) {
  const stars = [1, 2, 3, 4, 5];
  return (
    <div className="flex items-center gap-0.5" aria-label={`${rating} out of 5 stars`}>
      {stars.map((star) => {
        const isFilled = rating >= star;
        const isHalf = !isFilled && rating >= star - 0.5;
        return <StarIcon key={star} filled={isFilled} half={isHalf} />;
      })}
      <span className="ml-1.5 text-[11px] font-semibold text-amber-800 bg-amber-50 px-1.5 py-0.5 rounded border border-amber-200 font-mono">
        {rating.toFixed(1)}
      </span>
    </div>
  );
}

function getInitials(name: string): string {
  if (!name) return "?";
  const parts = name.trim().split(/\s+/);
  if (parts.length === 1) return parts[0].charAt(0).toUpperCase();
  return (parts[0].charAt(0) + parts[parts.length - 1].charAt(0)).toUpperCase();
}

function formatSyncTime(dateStr: string, standardized = false): string {
  if (!dateStr) return "Recently";
  if (standardized) return formatISTDateTime(dateStr);
  try {
    const date = new Date(dateStr);
    if (isNaN(date.getTime())) return dateStr;
    return new Intl.DateTimeFormat("en-US", {
      month: "short",
      day: "numeric",
      year: "numeric",
      hour: "numeric",
      minute: "2-digit",
    }).format(date);
  } catch {
    return dateStr;
  }
}

function ReviewerAvatar({
  name,
  photoUrl,
}: {
  name: string;
  photoUrl: string | null;
}) {
  const [imageError, setImageError] = useState(false);

  if (photoUrl && !imageError) {
    return (
      <img
        src={photoUrl}
        alt={name}
        width={40}
        height={40}
        className="w-10 h-10 rounded-full object-cover border border-slate-200 shrink-0 shadow-xs"
        style={{ width: 40, height: 40, minWidth: 40, maxWidth: 40 }}
        onError={() => setImageError(true)}
      />
    );
  }

  const colors = [
    "from-emerald-600 to-teal-700",
    "from-blue-600 to-indigo-700",
    "from-amber-600 to-orange-700",
    "from-purple-600 to-pink-700",
    "from-rose-600 to-red-700",
  ];
  const charCode = (name || "A").charCodeAt(0);
  const colorGrad = colors[charCode % colors.length];

  return (
    <div
      className={`w-10 h-10 rounded-full bg-gradient-to-br ${colorGrad} text-white font-bold text-xs flex items-center justify-center shrink-0 shadow-xs border border-white/40`}
      style={{ width: 40, height: 40, minWidth: 40, maxWidth: 40 }}
      aria-hidden="true"
    >
      {getInitials(name)}
    </div>
  );
}

function ReviewCardSkeleton() {
  return (
    <div className="bg-white rounded-xl border border-slate-200 p-6 shadow-xs animate-pulse flex flex-col justify-between h-56">
      <div>
        <div className="flex items-center justify-between gap-3 mb-4">
          <div className="flex items-center gap-3">
            <div
              className="w-10 h-10 rounded-full bg-slate-200 shrink-0"
              style={{ width: 40, height: 40 }}
            />
            <div className="space-y-1.5">
              <div className="w-28 h-3.5 bg-slate-200 rounded" />
              <div className="w-20 h-2.5 bg-slate-100 rounded" />
            </div>
          </div>
          <div className="w-16 h-4 bg-slate-200 rounded" />
        </div>
        <div className="space-y-2 mt-3">
          <div className="w-full h-3 bg-slate-200 rounded" />
          <div className="w-5/6 h-3 bg-slate-200 rounded" />
          <div className="w-3/5 h-3 bg-slate-100 rounded" />
        </div>
      </div>
      <div className="mt-4 pt-3 border-t border-slate-100 flex items-center justify-between">
        <div className="w-28 h-4 bg-slate-100 rounded-md" />
        <div className="w-16 h-3 bg-slate-100 rounded" />
      </div>
    </div>
  );
}

function ReviewsContent() {
  const searchParams = useSearchParams();
  const paramUserId = searchParams.get("user_id");
  const authSuccess = searchParams.get("auth") === "success";

  const [userId, setUserId] = useState<string | null>(null);
  const [reviews, setReviews] = useState<Review[] | null>(null);
  const [totalCount, setTotalCount] = useState<number>(0);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [isSyncing, setIsSyncing] = useState<boolean>(false);
  const [syncNotice, setSyncNotice] = useState<{
    type: "success" | "error" | "info" | "quota_pending";
    message: string;
  } | null>(null);
  const [showAuthBanner, setShowAuthBanner] = useState<boolean>(authSuccess);

  const [searchQuery, setSearchQuery] = useState("");
  const [ratingFilter, setRatingFilter] = useState<number | "all">("all");
  const [sortBy, setSortBy] = useState<"newest" | "highest" | "lowest">("newest");

  // Determine user ID on mount and persist
  useEffect(() => {
    let activeId = paramUserId;
    if (activeId) {
      localStorage.setItem("google_business_user_id", activeId);
      sessionStorage.setItem("google_business_user_id", activeId);
    } else {
      activeId =
        localStorage.getItem("google_business_user_id") ||
        sessionStorage.getItem("google_business_user_id");
    }
    setUserId(activeId);
  }, [paramUserId]);

  // Fetch reviews whenever userId is established
  useEffect(() => {
    if (!userId) {
      setIsLoading(false);
      setReviews([]);
      return;
    }

    async function fetchReviews() {
      setIsLoading(true);
      try {
        const res = await fetch(`${API_BASE_URL}/api/google/reviews/${userId}`);
        if (!res.ok) {
          throw new Error(`Failed to load reviews (${res.status})`);
        }
        const data: ReviewsResponse = await res.json();
        setReviews(data.reviews || []);
        setTotalCount(data.total ?? (data.reviews ? data.reviews.length : 0));
      } catch (err: unknown) {
        const errorMsg = err instanceof Error ? err.message : "Error fetching reviews";
        setSyncNotice({
          type: "error",
          message: errorMsg,
        });
        setReviews([]);
      } finally {
        setIsLoading(false);
      }
    }

    fetchReviews();
  }, [userId]);

  // Trigger explicit Google reviews sync
  async function handleManualSync() {
    if (!userId) {
      setSyncNotice({
        type: "quota_pending",
        message:
          "⚠️ Google Business API access is currently pending quota verification from Google. Existing cached reviews are displayed below.",
      });
      return;
    }

    setIsSyncing(true);
    setSyncNotice(null);
    try {
      const res = await fetch(`${API_BASE_URL}/api/google/sync-reviews/${userId}`, {
        method: "POST",
      });
      const data = await res.json().catch(() => ({}));

      if (!res.ok || data.status === "quota_pending" || data.status === "error") {
        setSyncNotice({
          type: "quota_pending",
          message:
            "⚠️ Google Business API access is currently pending quota verification from Google. Existing cached reviews are displayed below.",
        });
        return;
      }

      if (data.status === "no_accounts" || data.status === "no_locations") {
        setSyncNotice({
          type: "info",
          message: data.message || "No Google Business profile found for this account.",
        });
        return;
      }

      setSyncNotice({
        type: "success",
        message: data.message || "Customer reviews synced successfully!",
      });

      // Refetch latest reviews from DB
      const freshRes = await fetch(`${API_BASE_URL}/api/google/reviews/${userId}`);
      if (freshRes.ok) {
        const freshData: ReviewsResponse = await freshRes.json();
        setReviews(freshData.reviews || []);
        setTotalCount(freshData.total ?? freshData.reviews.length);
      }
    } catch {
      setSyncNotice({
        type: "quota_pending",
        message:
          "⚠️ Google Business API access is currently pending quota verification from Google. Existing cached reviews are displayed below.",
      });
    } finally {
      setIsSyncing(false);
    }
  }

  // Filter & sort logic
  const filteredReviews = useMemo(() => {
    if (!reviews) return [];
    return reviews
      .filter((rev) => {
        if (ratingFilter !== "all" && Math.floor(rev.star_rating) !== ratingFilter) {
          return false;
        }
        if (searchQuery.trim()) {
          const q = searchQuery.toLowerCase();
          const nameMatch = rev.reviewer_name?.toLowerCase().includes(q);
          const commentMatch = rev.comment?.toLowerCase().includes(q);
          return nameMatch || commentMatch;
        }
        return true;
      })
      .sort((a, b) => {
        if (sortBy === "highest") return b.star_rating - a.star_rating;
        if (sortBy === "lowest") return a.star_rating - b.star_rating;
        const dateA = a.timestamp_metadata?.synced_at === "utc-v1"
          ? parseApiDateTime(a.synced_at).getTime()
          : new Date(a.synced_at || a.review_created_at || 0).getTime();
        const dateB = b.timestamp_metadata?.synced_at === "utc-v1"
          ? parseApiDateTime(b.synced_at).getTime()
          : new Date(b.synced_at || b.review_created_at || 0).getTime();
        return dateB - dateA;
      });
  }, [reviews, ratingFilter, searchQuery, sortBy]);

  // Summary Metrics
  const averageRating = useMemo(() => {
    if (!reviews || reviews.length === 0) return "0.0";
    const sum = reviews.reduce((acc, r) => acc + (r.star_rating || 0), 0);
    return (sum / reviews.length).toFixed(1);
  }, [reviews]);

  const fiveStarPercentage = useMemo(() => {
    if (!reviews || reviews.length === 0) return 0;
    const count5 = reviews.filter((r) => r.star_rating >= 4.5).length;
    return Math.round((count5 / reviews.length) * 100);
  }, [reviews]);

  return (
    <div className="p-6 md:p-8 max-w-7xl mx-auto space-y-6 text-slate-800">
      {/* Breadcrumb & Metadata Navigation Bar */}
      <div className="flex items-center justify-between flex-wrap gap-3 pb-3 text-sm text-slate-500">
        <div className="flex items-center gap-2">
          <a
            href="/admin/dashboard"
            className="hover:text-[#2c7a5b] transition-colors font-medium flex items-center gap-1.5"
          >
            <span>CRM Dashboard</span>
          </a>
          <span className="text-slate-400">/</span>
          <span className="text-slate-800 font-semibold">Customer Reviews</span>
        </div>

        <div className="flex items-center gap-3">
          {userId && (
            <span className="px-2.5 py-1 rounded-md bg-white border border-slate-200 text-xs text-slate-600 font-mono shadow-xs">
              Account: #{userId}
            </span>
          )}
          <a
            href={`${API_BASE_URL}/api/google/login`}
            className="text-xs text-slate-600 hover:text-slate-900 transition-colors flex items-center gap-1.5 bg-white hover:bg-slate-50 border border-slate-200 px-3 py-1.5 rounded-lg shadow-xs"
          >
            <span className="font-bold text-[#4285f4] text-xs">G</span>
            <span>Switch Account</span>
          </a>
        </div>
      </div>

      {/* Auth Success Toast / Banner */}
      {showAuthBanner && (
        <div className="flex items-start justify-between gap-3 p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-900 shadow-xs animate-in fade-in duration-200">
          <div className="flex items-center gap-3">
            <div
              className="w-7 h-7 rounded-full bg-emerald-100 border border-emerald-300 text-emerald-800 flex items-center justify-center shrink-0"
              style={{ width: 28, height: 28, minWidth: 28, maxWidth: 28 }}
            >
              <svg
                width={14}
                height={14}
                className="w-3.5 h-3.5 shrink-0"
                style={{ width: 14, height: 14, minWidth: 14, maxWidth: 14 }}
                fill="none"
                viewBox="0 0 24 24"
                stroke="currentColor"
                strokeWidth="2.5"
              >
                <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" />
              </svg>
            </div>
            <div>
              <h4 className="font-semibold text-sm text-emerald-950">
                Google Business Authenticated
              </h4>
              <p className="text-xs text-emerald-800 mt-0.5">
                Your store reviews have been linked and are automatically syncing in real time.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setShowAuthBanner(false)}
            className="text-emerald-700 hover:text-emerald-950 text-xs font-bold p-1 rounded hover:bg-emerald-100/60 transition-colors"
            aria-label="Dismiss banner"
          >
            ✕
          </button>
        </div>
      )}

      {/* Sync Result Feedback Notice / Quota Alert Banner */}
      {syncNotice && (
        syncNotice.type === "quota_pending" || syncNotice.type === "error" ? (
          <div className="bg-amber-50 border border-amber-200 text-amber-800 rounded-lg p-4 flex items-center justify-between text-sm">
            <span>{syncNotice.message}</span>
            <button
              type="button"
              onClick={() => setSyncNotice(null)}
              className="font-bold text-amber-800 hover:text-amber-950 p-1 ml-3 transition-colors"
              aria-label="Dismiss banner"
            >
              ✕
            </button>
          </div>
        ) : (
          <div
            className={`flex items-start justify-between gap-3 p-3.5 rounded-xl text-xs border shadow-xs ${
              syncNotice.type === "success"
                ? "bg-emerald-50 border-emerald-200 text-emerald-900"
                : "bg-blue-50 border-blue-200 text-blue-900"
            }`}
          >
            <div className="flex items-center gap-2.5">
              <span className="text-sm select-none">
                {syncNotice.type === "success" ? "✨" : "ℹ️"}
              </span>
              <p className="font-medium">{syncNotice.message}</p>
            </div>
            <button
              type="button"
              onClick={() => setSyncNotice(null)}
              className="font-bold text-slate-500 hover:text-slate-800 text-xs p-1"
              aria-label="Dismiss banner"
            >
              ✕
            </button>
          </div>
        )
      )}

      {/* Header Section: Title, Subtitle, Connection Badge, Review Count & Sync Button */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 pb-2 border-b border-slate-200">
        <div>
          <div className="flex items-center gap-3 flex-wrap">
            <h1 className="text-2xl md:text-3xl font-bold tracking-tight text-slate-900 leading-tight">
              Customer Reviews
            </h1>
            {/* Connection Status Badge */}
            <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium bg-emerald-50 text-emerald-700 border border-emerald-200 shadow-xs">
              <span
                className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse shrink-0"
                style={{ width: 8, height: 8, minWidth: 8, maxWidth: 8 }}
              />
              <span>● Connected via Google Business</span>
            </span>
          </div>
          <p className="text-sm text-slate-500 mt-1">
            Real-time customer feedback, ratings, and testimonials fetched from your official Google Business Profile.
          </p>
        </div>

        <div className="flex items-center gap-3 flex-wrap self-start md:self-auto">
          {/* Total reviews count indicator */}
          <div className="flex items-center gap-2 px-3.5 py-2 rounded-lg bg-white border border-slate-200 shadow-xs">
            <span className="text-xs text-slate-500 font-medium">Total Reviews:</span>
            <span className="text-xs font-mono font-bold text-emerald-700 bg-emerald-50 px-2 py-0.5 rounded border border-emerald-200">
              {isLoading ? "..." : totalCount}
            </span>
          </div>

          {/* Sync Reviews Button */}
          <button
            type="button"
            onClick={handleManualSync}
            disabled={isSyncing || isLoading || !userId}
            className="inline-flex items-center px-4 py-2 rounded-lg bg-[#2c7a5b] hover:bg-[#23634a] text-white text-xs font-semibold transition-all shadow-xs disabled:opacity-50 disabled:cursor-not-allowed active:scale-95"
          >
            <svg
              width={16}
              height={16}
              className={`w-4 h-4 mr-2 shrink-0 ${isSyncing ? "animate-spin" : ""}`}
              style={{ width: 16, height: 16, minWidth: 16, maxWidth: 16 }}
              fill="none"
              viewBox="0 0 24 24"
              stroke="currentColor"
              strokeWidth="2.2"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15"
              />
            </svg>
            <span>{isSyncing ? "Syncing..." : "Sync Reviews"}</span>
          </button>
        </div>
      </div>

      {/* Summary Metrics Cards */}
      {reviews && reviews.length > 0 && (
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs flex items-center gap-4">
            <div
              className="w-12 h-12 rounded-xl bg-amber-50 border border-amber-200 flex items-center justify-center text-amber-500 text-xl font-bold shrink-0"
              style={{ width: 48, height: 48 }}
            >
              ★
            </div>
            <div>
              <p className="text-xs font-medium text-slate-500">Average Rating</p>
              <div className="flex items-baseline gap-2 mt-0.5">
                <h3 className="text-2xl font-bold text-slate-900">{averageRating}</h3>
                <span className="text-xs text-slate-400">/ 5.0</span>
              </div>
            </div>
          </div>

          <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs flex items-center gap-4">
            <div
              className="w-12 h-12 rounded-xl bg-emerald-50 border border-emerald-200 flex items-center justify-center text-[#2c7a5b] text-xl font-bold shrink-0"
              style={{ width: 48, height: 48 }}
            >
              💬
            </div>
            <div>
              <p className="text-xs font-medium text-slate-500">Verified Reviews</p>
              <div className="flex items-baseline gap-2 mt-0.5">
                <h3 className="text-2xl font-bold text-slate-900">{totalCount}</h3>
                <span className="text-xs text-emerald-700 bg-emerald-50 px-1.5 py-0.5 rounded border border-emerald-200 font-medium">
                  Google Synced
                </span>
              </div>
            </div>
          </div>

          <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs flex items-center gap-4">
            <div
              className="w-12 h-12 rounded-xl bg-blue-50 border border-blue-200 flex items-center justify-center text-blue-600 text-xl font-bold shrink-0"
              style={{ width: 48, height: 48 }}
            >
              🏆
            </div>
            <div>
              <p className="text-xs font-medium text-slate-500">5-Star Customer Share</p>
              <div className="flex items-baseline gap-2 mt-0.5">
                <h3 className="text-2xl font-bold text-slate-900">{fiveStarPercentage}%</h3>
                <span className="text-xs text-slate-400">Top Satisfaction</span>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Filter and Search Bar */}
      {reviews && reviews.length > 0 && (
        <div className="bg-white p-3.5 rounded-xl border border-slate-200 shadow-xs flex flex-wrap items-center justify-between gap-3">
          {/* Search Box */}
          <div className="relative flex-1 min-w-[200px] max-w-md">
            <svg
              width={16}
              height={16}
              className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none shrink-0"
              style={{ width: 16, height: 16, minWidth: 16, maxWidth: 16 }}
              fill="none"
              viewBox="0 0 24 24"
              stroke="currentColor"
              strokeWidth="2"
            >
              <path strokeLinecap="round" strokeLinejoin="round" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
            </svg>
            <input
              type="text"
              placeholder="Search reviews by name or keyword..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full text-xs pl-9 pr-3 py-2 rounded-lg border border-slate-200 bg-slate-50 text-slate-800 placeholder-slate-400 focus:outline-none focus:border-[#2c7a5b] transition-all"
            />
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            {/* Star Rating Filter */}
            <div className="flex items-center gap-1 bg-slate-100 p-1 rounded-lg border border-slate-200 text-xs">
              {(["all", 5, 4, 3, 2, 1] as const).map((r) => (
                <button
                  key={String(r)}
                  type="button"
                  onClick={() => setRatingFilter(r)}
                  className={`px-2.5 py-1 rounded-md font-medium transition-all ${
                    ratingFilter === r
                      ? "bg-white text-slate-900 font-semibold shadow-xs"
                      : "text-slate-500 hover:text-slate-900"
                  }`}
                >
                  {r === "all" ? "All" : `${r} ★`}
                </button>
              ))}
            </div>

            {/* Sort Dropdown */}
            <select
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value as "newest" | "highest" | "lowest")}
              className="text-xs bg-slate-50 border border-slate-200 rounded-lg px-2.5 py-2 text-slate-700 font-medium focus:outline-none focus:border-[#2c7a5b]"
            >
              <option value="newest">Sort: Most Recent</option>
              <option value="highest">Sort: Highest Rating</option>
              <option value="lowest">Sort: Lowest Rating</option>
            </select>
          </div>
        </div>
      )}

      {/* Content Area */}
      {isLoading ? (
        /* Skeletons */
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
          {Array.from({ length: 6 }).map((_, index) => (
            <ReviewCardSkeleton key={index} />
          ))}
        </div>
      ) : !userId ? (
        /* Unlinked User ID State */
        <div className="border border-slate-200 rounded-xl p-10 text-center bg-white shadow-sm max-w-xl mx-auto my-8 space-y-4">
          <div
            className="w-12 h-12 rounded-xl bg-amber-50 border border-amber-200 text-amber-600 flex items-center justify-center text-xl mx-auto shrink-0 shadow-xs"
            style={{ width: 48, height: 48 }}
          >
            💡
          </div>
          <div className="space-y-1.5">
            <h3 className="text-lg font-bold text-slate-900">Google Business Account Required</h3>
            <p className="text-sm text-slate-500 max-w-md mx-auto leading-relaxed">
              Connect your official Google Business account to sync and manage customer reviews directly inside your CRM.
            </p>
          </div>
          <div className="pt-2">
            <a
              href={`${API_BASE_URL}/api/google/login`}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-[#2c7a5b] hover:bg-[#23634a] text-white text-xs font-semibold transition-all shadow-xs active:scale-95"
            >
              <span className="font-bold text-white text-xs">G</span>
              <span>Sign in with Google Business</span>
            </a>
          </div>
        </div>
      ) : reviews && reviews.length === 0 ? (
        /* Empty State Card */
        <div className="border border-slate-200 rounded-xl p-10 text-center bg-white shadow-sm max-w-xl mx-auto my-8 space-y-4">
          <svg
            width={40}
            height={40}
            className="w-10 h-10 text-slate-400 mx-auto mb-3 shrink-0"
            style={{ width: 40, height: 40, minWidth: 40, maxWidth: 40 }}
            fill="none"
            viewBox="0 0 24 24"
            stroke="currentColor"
            strokeWidth="1.5"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              d="M8 12h.01M12 12h.01M16 12h.01M21 12c0 4.418-4.03 8-9 8a9.863 9.863 0 01-4.255-.949L3 20l1.395-3.72C3.512 15.042 3 13.574 3 12c0-4.418 4.03-8 9-8s9 3.582 9 8z"
            />
          </svg>
          <div className="space-y-1.5">
            <h3 className="text-lg font-bold text-slate-900">No Reviews Found Yet</h3>
            <p className="text-sm text-slate-500 max-w-md mx-auto leading-relaxed">
              Once customer reviews are posted on your Google Business Profile, they will automatically appear here.
            </p>
          </div>
          <div className="pt-2">
            <button
              type="button"
              onClick={handleManualSync}
              disabled={isSyncing}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 text-xs font-semibold transition-colors shadow-xs disabled:opacity-50"
            >
              <svg
                width={14}
                height={14}
                className={`w-3.5 h-3.5 shrink-0 ${isSyncing ? "animate-spin" : ""}`}
                style={{ width: 14, height: 14, minWidth: 14, maxWidth: 14 }}
                fill="none"
                viewBox="0 0 24 24"
                stroke="currentColor"
                strokeWidth="2"
              >
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15"
                />
              </svg>
              <span>{isSyncing ? "Checking Google..." : "Check Google Business Now"}</span>
            </button>
          </div>
        </div>
      ) : filteredReviews.length === 0 ? (
        /* Filter produced no results */
        <div className="bg-white border border-slate-200 p-8 rounded-xl text-center max-w-md mx-auto shadow-xs space-y-2">
          <p className="text-sm font-semibold text-slate-800">No matching reviews found</p>
          <p className="text-xs text-slate-500">
            Try adjusting your search query or selected star rating.
          </p>
          <button
            type="button"
            onClick={() => {
              setSearchQuery("");
              setRatingFilter("all");
            }}
            className="mt-2 text-xs font-semibold text-[#2c7a5b] hover:underline"
          >
            Reset all filters
          </button>
        </div>
      ) : (
        /* Review Cards Responsive Grid */
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
          {filteredReviews.map((review) => (
            <article
              key={review.id || review.review_id}
              className="bg-white border border-slate-200 shadow-sm hover:shadow-md rounded-xl p-6 transition-all flex flex-col justify-between group"
            >
              <div>
                {/* Reviewer Header */}
                <div className="flex items-start justify-between gap-3 mb-3">
                  <div className="flex items-center gap-3 min-w-0">
                    <ReviewerAvatar
                      name={review.reviewer_name || "Customer"}
                      photoUrl={review.reviewer_photo_url}
                    />
                    <div className="min-w-0">
                      <h3 className="text-sm font-bold text-slate-900 truncate">
                        {review.reviewer_name || "Google Reviewer"}
                      </h3>
                      <span className="inline-flex items-center gap-1 text-[11px] text-slate-500 font-medium">
                        <svg
                          width={12}
                          height={12}
                          className="w-3 h-3 text-[#4285f4] shrink-0 inline-block"
                          style={{ width: 12, height: 12, minWidth: 12, maxWidth: 12 }}
                          viewBox="0 0 24 24"
                          fill="currentColor"
                        >
                          <path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm-2 15l-5-5 1.41-1.41L10 14.17l7.59-7.59L19 8l-9 9z" />
                        </svg>
                        <span>Verified Google Customer</span>
                      </span>
                    </div>
                  </div>
                </div>

                {/* Stars */}
                <div className="mb-3">
                  <StarRating rating={review.star_rating} />
                </div>

                {/* Comment Text */}
                <div className="text-xs text-slate-700 leading-relaxed line-clamp-6">
                  {review.comment ? (
                    <p className="whitespace-pre-line italic text-slate-800">
                      &ldquo;{review.comment}&rdquo;
                    </p>
                  ) : (
                    <p className="text-slate-400 italic">No written comment provided.</p>
                  )}
                </div>
              </div>

              {/* Timestamp Badge Footer */}
              <div className="mt-4 pt-3 border-t border-slate-100 flex items-center justify-between text-[11px] text-slate-500">
                <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-slate-50 text-[#2c7a5b] font-medium border border-slate-200">
                  <svg
                    width={12}
                    height={12}
                    className="w-3 h-3 text-[#2c7a5b] shrink-0 inline-block"
                    style={{ width: 12, height: 12, minWidth: 12, maxWidth: 12 }}
                    fill="none"
                    viewBox="0 0 24 24"
                    stroke="currentColor"
                  >
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
                  </svg>
                  <span>Synced: {formatSyncTime(
                    review.synced_at,
                    review.timestamp_metadata?.synced_at === "utc-v1",
                  )}</span>
                </span>

                <span className="text-slate-400 font-mono text-[10px]">
                  ID: {review.review_id ? review.review_id.slice(-6) : review.id}
                </span>
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}

export default function CustomerReviewsPage() {
  return (
    <Suspense
      fallback={
        <div className="loading-screen">
          <p className="text-xs font-semibold text-slate-500">Loading customer reviews...</p>
        </div>
      }
    >
      <AdminLayout>
        <ReviewsContent />
      </AdminLayout>
    </Suspense>
  );
}
