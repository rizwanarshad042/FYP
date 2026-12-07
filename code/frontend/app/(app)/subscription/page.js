"use client";

import { useState } from "react";
import { api, fmtDate, rs } from "@/lib/api";
import { useAuth } from "@/components/AuthProvider";
import { Alert, Badge, ErrorBox, Field, Loading, Modal, PageHead, useData, useToast } from "@/components/ui";

export default function Subscription() {
  const { refresh } = useAuth();
  const toast = useToast();
  const { data, error, loading, reload } = useData(() => api("/api/subscription"));
  const [pay, setPay] = useState(false);

  async function downgrade() {
    if (!confirm("Downgrade to Free? Your data is kept, but forecasts and recommendations will be hidden.")) return;
    try {
      const r = await api("/api/subscription/downgrade", { method: "POST" });
      toast(r.message);
      await refresh();
      reload();
    } catch (e) { toast(e.message, "error"); }
  }

  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  return (
    <>
      <PageHead title="Subscription" subtitle="Choose the plan that fits your business. Payments are simulated in this version." />
      <div className="grid g2" style={{ marginBottom: 20 }}>
        {data.plans.map((p) => {
          const current = data.plan === p.plan;
          return (
            <div key={p.plan} className={`card plan-card ${current ? "current" : ""}`}>
              <div className="row between"><h2>{p.name}</h2>{current && <Badge tone="primary">Current plan</Badge>}</div>
              <div><span className="price">{p.price ? rs(p.price) : "Free"}</span>{p.price > 0 && <span className="muted"> / month</span>}</div>
              <ul>{p.features.map((f) => <li key={f}>{f}</li>)}</ul>
              <div style={{ marginTop: "auto" }}>
                {!current && p.plan === "paid" && <button className="btn primary lg block" onClick={() => setPay(true)}>Upgrade to {p.name}</button>}
                {!current && p.plan === "free" && <button className="btn block" onClick={downgrade}>Downgrade to Free</button>}
              </div>
            </div>
          );
        })}
      </div>
      <div className="grid g2">
        <div className="card">
          <div className="card-head"><h2>Plan history</h2></div>
          <div className="card-body">
            <table className="table">
              <thead><tr><th>Plan</th><th>From</th><th>To</th></tr></thead>
              <tbody>{data.history.map((h, i) => <tr key={i}><td><Badge>{h.plan}</Badge></td><td>{fmtDate(h.start_date)}</td><td>{h.end_date ? fmtDate(h.end_date) : "current"}</td></tr>)}</tbody>
            </table>
          </div>
        </div>
        <div className="card">
          <div className="card-head"><h2>Payments</h2></div>
          <div className="card-body">
            {!data.payments.length ? <p className="muted">No payments yet.</p> : (
              <table className="table">
                <thead><tr><th>Date</th><th>Card</th><th className="right">Amount</th><th>Result</th></tr></thead>
                <tbody>{data.payments.map((p) => (
                  <tr key={p.id}><td>{fmtDate(p.created_at, true)}</td><td>•••• {p.card_last4}</td><td className="right">{rs(p.amount)}</td>
                    <td><Badge tone={p.success ? "ok" : "danger"}>{p.success ? "Approved" : p.message}</Badge></td></tr>
                ))}</tbody>
              </table>
            )}
          </div>
        </div>
      </div>
      {pay && <PayModal price={data.plans[1].price} onClose={() => setPay(false)} onPaid={async () => { setPay(false); await refresh(); reload(); toast("Welcome to the Growth plan! Run a forecast to get recommendations."); }} onFailed={reload} />}
    </>
  );
}

function PayModal({ price, onClose, onPaid, onFailed }) {
  const [f, setF] = useState({ card_number: "", expiry: "", cvv: "", name_on_card: "" });
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      await api("/api/subscription/upgrade", { method: "POST", body: f });
      onPaid();
    } catch (e2) {
      setErr(e2.message);
      onFailed();
    } finally { setBusy(false); }
  }
  return (
    <Modal title="Upgrade to Growth" onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <Alert level="info">Simulated payment of <b>{rs(price)}</b>. Test card <span className="kbd">4242 4242 4242 4242</span> succeeds; <span className="kbd">4000 0000 0000 0002</span> is declined.</Alert>
        <Field label="Name on card"><input className="input" required value={f.name_on_card} onChange={(e) => setF({ ...f, name_on_card: e.target.value })} /></Field>
        <Field label="Card number"><input className="input" required inputMode="numeric" value={f.card_number} onChange={(e) => setF({ ...f, card_number: e.target.value })} placeholder="4242 4242 4242 4242" /></Field>
        <div className="form-grid">
          <Field label="Expiry (MM/YY)"><input className="input" required value={f.expiry} onChange={(e) => setF({ ...f, expiry: e.target.value })} placeholder="12/29" /></Field>
          <Field label="CVV"><input className="input" required value={f.cvv} onChange={(e) => setF({ ...f, cvv: e.target.value })} placeholder="123" /></Field>
        </div>
        {err && <Alert level="danger">{err}</Alert>}
        <button className="btn primary lg" disabled={busy}>{busy ? "Processing..." : `Pay ${rs(price)}`}</button>
      </form>
    </Modal>
  );
}
