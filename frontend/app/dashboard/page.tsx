"use client";

import { Suspense, useEffect } from "react";
import { useRouter, useSearchParams } from "next/navigation";

function DashboardRedirectHandler() {
  const router = useRouter();
  const searchParams = useSearchParams();

  useEffect(() => {
    const userId = searchParams.get("user_id");
    const accessToken = searchParams.get("access_token");

    if (userId) {
      localStorage.setItem("google_business_user_id", userId);
      sessionStorage.setItem("google_business_user_id", userId);
    }

    if (accessToken) {
      sessionStorage.setItem("access_token", accessToken);
    }

    // Cleanly navigate to the main admin dashboard without lingering query params
    router.replace("/admin/dashboard");
  }, [router, searchParams]);

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex items-center justify-center p-6">
      <div className="flex flex-col items-center gap-3">
        <div
          className="w-8 h-8 border-2 border-emerald-500 border-t-transparent rounded-full animate-spin"
          style={{ width: 32, height: 32 }}
        />
        <p className="text-xs font-semibold text-slate-400">Loading your CRM workspace...</p>
      </div>
    </div>
  );
}

export default function DashboardPage() {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen bg-slate-950 text-slate-100 flex items-center justify-center p-6">
          <p className="text-xs font-semibold text-slate-400">Loading...</p>
        </div>
      }
    >
      <DashboardRedirectHandler />
    </Suspense>
  );
}

