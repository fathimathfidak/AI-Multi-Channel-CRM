"use client";

import { FormEvent, useState } from "react";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8001";

type RegistrationFormProps = {
  roleId: 2 | 3;
};

type RegistrationValues = {
  first_name: string;
  last_name: string;
  email: string;
  phone: string;
  password: string;
  confirm_password: string;
};

const roleNames: Record<RegistrationFormProps["roleId"], string> = {
  2: "Business Manager",
  3: "Sales Person",
};

const initialValues: RegistrationValues = {
  first_name: "",
  last_name: "",
  email: "",
  phone: "",
  password: "",
  confirm_password: "",
};

function MailIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className="register-field-icon">
      <path d="M4 6.5h16v11H4z" />
      <path d="m4.5 7 7.5 6 7.5-6" />
    </svg>
  );
}

function EyeIcon({ visible }: { visible: boolean }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className="register-eye-icon">
      {visible ? <path d="m4 4 16 16M10.6 10.6a2 2 0 0 0 2.8 2.8M9.9 5.3A10.8 10.8 0 0 1 12 5c5 0 8.5 5 8.5 5a15 15 0 0 1-3.1 3.3M6.3 7.1C4.5 8.5 3.5 10 3.5 10S7 15 12 15c.7 0 1.3-.1 1.9-.2" /> : <><path d="M3.5 12S7 7 12 7s8.5 5 8.5 5-3.5 5-8.5 5-8.5-5-8.5-5Z" /><circle cx="12" cy="12" r="2" /></>}
    </svg>
  );
}

export default function RegistrationForm({ roleId }: RegistrationFormProps) {
  const [values, setValues] = useState(initialValues);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isPasswordVisible, setIsPasswordVisible] = useState(false);
  const [isConfirmVisible, setIsConfirmVisible] = useState(false);

  const roleName = roleNames[roleId];

  function updateValue(field: keyof RegistrationValues, value: string) {
    setValues((current) => ({ ...current, [field]: value }));
    setError("");
    setSuccess("");
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setSuccess("");

    if (!values.first_name.trim() || !values.last_name.trim() || !values.email.trim() || !values.phone.trim()) {
      setError("Complete all fields to continue.");
      return;
    }

    if (!values.email.includes("@")) {
      setError("Enter a valid email address.");
      return;
    }

    if (!values.password) {
      setError("Enter a password.");
      return;
    }

    if (!values.confirm_password) {
      setError("Confirm your password.");
      return;
    }

    if (values.password !== values.confirm_password) {
      setError("Passwords do not match.");
      return;
    }

    const payload = {
      first_name: values.first_name.trim(),
      last_name: values.last_name.trim(),
      email: values.email.trim().toLowerCase(),
      phone: values.phone.trim(),
      password: values.password,
      user_type_id: roleId,
    };

    setIsSubmitting(true);
    try {
      const response = await fetch(`${apiUrl}/auth/register`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      if (!response.ok) {
        const result = await response.json().catch(() => null);
        setError(result?.detail ?? "Registration could not be completed.");
        return;
      }

      setSuccess("Account created. You can sign in now.");
      setValues(initialValues);
    } catch {
      setError("The server could not be reached. Please try again.");
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <main className="staff-auth-page registration-page">
      <section className="staff-auth-card registration-card">
        <div className="staff-card-heading registration-heading">
          <h1>Create {roleName} Account</h1>
          <p>Enter your details to get started</p>
        </div>

        <form className="registration-form" onSubmit={handleSubmit} noValidate>
          <div className="registration-field-grid">
            <label className="registration-field">
              <span>First Name</span>
              <input type="text" autoComplete="given-name" value={values.first_name} onChange={(event) => updateValue("first_name", event.target.value)} />
            </label>
            <label className="registration-field">
              <span>Last Name</span>
              <input type="text" autoComplete="family-name" value={values.last_name} onChange={(event) => updateValue("last_name", event.target.value)} />
            </label>
          </div>

          <label className="registration-field">
            <span>Email</span>
            <span className="registration-input-wrap"><MailIcon /><input type="email" autoComplete="email" value={values.email} onChange={(event) => updateValue("email", event.target.value)} /></span>
          </label>

          <label className="registration-field">
            <span>Phone</span>
            <input type="tel" autoComplete="tel" value={values.phone} onChange={(event) => updateValue("phone", event.target.value)} />
          </label>

          <label className="registration-field">
            <span>Password</span>
            <span className="registration-input-wrap"><input type={isPasswordVisible ? "text" : "password"} autoComplete="new-password" value={values.password} onChange={(event) => updateValue("password", event.target.value)} /><button className="registration-visibility-button" type="button" aria-label={isPasswordVisible ? "Hide password" : "Show password"} onClick={() => setIsPasswordVisible((current) => !current)}><EyeIcon visible={isPasswordVisible} /></button></span>
          </label>

          <label className="registration-field">
            <span>Confirm Password</span>
            <span className="registration-input-wrap"><input type={isConfirmVisible ? "text" : "password"} autoComplete="new-password" value={values.confirm_password} onChange={(event) => updateValue("confirm_password", event.target.value)} /><button className="registration-visibility-button" type="button" aria-label={isConfirmVisible ? "Hide confirmation password" : "Show confirmation password"} onClick={() => setIsConfirmVisible((current) => !current)}><EyeIcon visible={isConfirmVisible} /></button></span>
          </label>

          {error && <p className="registration-error" role="alert">{error}</p>}
          {success && <p className="registration-success" role="status">{success}</p>}
          <button className="staff-submit-button registration-submit-button" type="submit" disabled={isSubmitting}>
            {isSubmitting ? "Creating account..." : "Create account"}
          </button>
        </form>

        <a className="register-back-link" href="/register">Back to role selection</a>
      </section>
    </main>
  );
}
