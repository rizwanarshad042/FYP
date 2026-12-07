"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useAuth } from "@/components/AuthProvider";
import AuthLayout from "@/components/AuthLayout";
import { Alert, Field } from "@/components/ui";

const DEMO = [
  ["Owner (paid plan)", "owner@demo.pk", "Demo@1234"],
  ["Store manager", "manager@demo.pk", "Demo@1234"],
  ["Owner (free plan)", "free@demo.pk", "Demo@1234"],
  ["System admin", "admin@stocksense.pk", "Admin@1234"],
];

export default function LoginPage() {
  const { login } = useAuth();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const u = await login(email, password);
      router.replace(u.role === "admin" ? "/admin" : u.role === "manager" ? "/pos" : "/dashboard");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthLayout>
      <h1 style={{ fontSize: 26 }}>Welcome back</h1>
      <p className="muted" style={{ margin: "6px 0 22px" }}>Log in to manage your stores.</p>
      <form className="stack" onSubmit={submit}>
        {error && <Alert level="danger">{error}</Alert>}
        <Field label="Email">
          <input className="input" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoFocus />
        </Field>
        <Field label="Password">
          <input className="input" type="password" required value={password} onChange={(e) => setPassword(e.target.value)} />
        </Field>
        <button className="btn primary lg block" disabled={busy}>{busy ? "Logging in..." : "Log in"}</button>
      </form>
      <p style={{ marginTop: 18 }} className="muted">
        New to StockSense? <Link href="/signup">Create a business account</Link>
      </p>
      <div className="card" style={{ marginTop: 26 }}>
        <div className="card-pad">
          <div className="small muted" style={{ fontWeight: 600, marginBottom: 8 }}>DEMO ACCOUNTS</div>
          {DEMO.map(([label, em, pw]) => (
            <button key={em} type="button" className="btn ghost sm block" style={{ justifyContent: "space-between", marginBottom: 2 }}
              onClick={() => { setEmail(em); setPassword(pw); }}>
              <span>{label}</span><span className="muted">{em}</span>
            </button>
          ))}
        </div>
      </div>
    </AuthLayout>
  );
}
