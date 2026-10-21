"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";

function MailIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className="staff-field-icon">
      <path d="M4 6.5h16v11H4z" />
      <path d="m4.5 7 7.5 6 7.5-6" />
    </svg>
  );
}

function LockIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className="staff-field-icon">
      <rect x="5" y="10" width="14" height="10" rx="1.5" />
      <path d="M8 10V7a4 4 0 0 1 8 0v3" />
    </svg>
  );
}

function EyeIcon({ isVisible }: { isVisible: boolean }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className="staff-eye-icon">
      {isVisible ? (
        <>
          <path d="m4 4 16 16M10.6 10.6a2 2 0 0 0 2.8 2.8M9.9 5.3A10.8 10.8 0 0 1 12 5c5 0 8.5 5 8.5 5a15 15 0 0 1-3.1 3.3M6.3 7.1C4.5 8.5 3.5 10 3.5 10S7 15 12 15c.7 0 1.3-.1 1.9-.2" />
        </>
      ) : (
        <>
          <path d="M3.5 12S7 7 12 7s8.5 5 8.5 5-3.5 5-8.5 5-8.5-5-8.5-5Z" />
          <circle cx="12" cy="12" r="2" />
        </>
      )}
    </svg>
  );
}

export default function StaffLoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [isVisible, setIsVisible] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");

    if (!email.trim() || !email.includes("@")) {
      setError("Enter a valid email address.");
      return;
    }

    if (!password) {
      setError("Enter your password.");
      return;
    }

    setIsSubmitting(true);

    try {
      const response = await fetch(`${apiUrl}/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password, login_type: "staff" }),
      });

      if (!response.ok) {
        const result = await response.json().catch(() => ({}));
        setError(result.detail || "The email or password is incorrect.");
        return;
      }

      const result = await response.json();
      sessionStorage.setItem("access_token", result.access_token);

      if (result.user?.user_type_id === 2) {
        router.replace("/business-manager");
        return;
      }

      if (result.user?.user_type_id === 3) {
        router.replace("/sales-person");
        return;
      }

      sessionStorage.removeItem("access_token");
      setError("This account does not have staff access.");
    } catch {
      setError("The server could not be reached. Please try again.");
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <main className="staff-auth-page">
      <section className="staff-auth-card">
        <div className="staff-card-heading">
          <h1><span>Welcome</span> <strong>back!</strong></h1>
          <p>Sign in to continue to your account</p>
        </div>

        <form className="staff-auth-form" onSubmit={handleSubmit} noValidate>
          <div className="staff-field-group">
            <label htmlFor="staff-email">Email address</label>
            <div className="staff-input-wrap">
            <MailIcon />
            <input
              id="staff-email"
              type="email"
              autoComplete="email"
              required
              placeholder="Enter your email address"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
            </div>
          </div>

          <div className="staff-field-group">
            <label htmlFor="staff-password">Password</label>
            <div className="staff-input-wrap">
              <LockIcon />
              <input
                id="staff-password"
                type={isVisible ? "text" : "password"}
                autoComplete="current-password"
                required
                placeholder="Enter your password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
              />
              <button
                className="staff-visibility-button"
                type="button"
                aria-label={isVisible ? "Hide password" : "Show password"}
                onClick={() => setIsVisible((prev) => !prev)}
              >
                <EyeIcon isVisible={isVisible} />
              </button>
            </div>
          </div>

          <div className="staff-forgot-row">
            <a href="#forgot-password">Forgot password?</a>
          </div>

          {error && (
            <p className="staff-form-error" role="alert">
              {error}
            </p>
          )}

          <button className="staff-submit-button" type="submit" disabled={isSubmitting}>
            {isSubmitting ? "Signing in..." : "Sign In →"}
          </button>

          <div className="staff-register-row">
            <span className="staff-register-copy">New here?</span>
            <a className="staff-register-link" href="/register">
              Create account
            </a>
          </div>
        </form>
      </section>
    </main>
  );
}
