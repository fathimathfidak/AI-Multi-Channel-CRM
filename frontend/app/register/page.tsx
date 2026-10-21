import Link from "next/link";

const roles = [
  {
    title: "Sales Person",
    description: "Manage and work on assigned leads.",
    href: "/register/sales-person",
  },
  {
    title: "Business Manager",
    description: "Manage sales operations and team activity.",
    href: "/register/business-manager",
  },
];

export default function RegisterRolePage() {
  return (
    <main className="staff-auth-page register-page">
      <section className="staff-auth-card register-card">
        <div className="staff-card-heading register-heading">
          <h1>Create your account</h1>
          <p>Choose your role to get started</p>
        </div>

        <div className="register-role-list">
          {roles.map((role) => (
            <Link className="register-role-card" href={role.href} key={role.href}>
              <span className="register-role-mark" aria-hidden="true" />
              <span className="register-role-content">
                <strong>{role.title}</strong>
                <span>{role.description}</span>
              </span>
              <span className="register-role-arrow" aria-hidden="true">
                &rarr;
              </span>
            </Link>
          ))}
        </div>

        <Link className="register-back-link" href="/staff-login">
          <span aria-hidden="true">&larr;</span> Back to sign in
        </Link>
      </section>
    </main>
  );
}
