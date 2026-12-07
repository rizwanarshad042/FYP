"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useAuth } from "@/components/AuthProvider";
import AuthLayout from "@/components/AuthLayout";
import { Alert, Field } from "@/components/ui";

export default function SignupPage() {
  const { register } = useAuth();
  const router = useRouter();
  const [f, setF] = useState({ business_name: "", name: "", email: "", password: "", confirm: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });

  async function submit(e) {
    e.preventDefault();
    if (f.password !== f.confirm) return setError("Passwords do not match");
    if (f.password.length < 8) return setError("Password must be at least 8 characters");
    setBusy(true);
    setError("");
    try {
      const { confirm, ...payload } = f;
      await register(payload);
      router.replace("/dashboard");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthLayout>
      <h1 style={{ fontSize: 26 }}>Create your business account</h1>
      <p className="muted" style={{ margin: "6px 0 22px" }}>Start free. Upgrade any time for forecasts and recommendations.</p>
      <form className="stack" onSubmit={submit}>
        {error && <Alert level="danger">{error}</Alert>}
        <Field label="Business name">
          <input className="input" required value={f.business_name} onChange={set("business_name")} placeholder="e.g. Usman Shoes" />
        </Field>
        <Field label="Your name">
          <input className="input" required value={f.name} onChange={set("name")} />
        </Field>
        <Field label="Email">
          <input className="input" type="email" required value={f.email} onChange={set("email")} />
        </Field>
        <div className="form-grid">
          <Field label="Password">
            <input className="input" type="password" required value={f.password} onChange={set("password")} />
          </Field>
          <Field label="Confirm password">
            <input className="input" type="password" required value={f.confirm} onChange={set("confirm")} />
          </Field>
        </div>
        <button className="btn primary lg block" disabled={busy}>{busy ? "Creating account..." : "Create account"}</button>
      </form>
      <p style={{ marginTop: 18 }} className="muted">
        Already have an account? <Link href="/login">Log in</Link>
      </p>
    </AuthLayout>
  );
}
