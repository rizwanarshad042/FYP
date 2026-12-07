"use client";

import { useState } from "react";
import { api, fmtDate, rs } from "@/lib/api";
import { Badge, Empty, ErrorBox, Field, Loading, Modal, PageHead, Pager, useData, useToast } from "@/components/ui";

const STATUSES = ["", "Healthy", "Low stock", "Out of stock", "Slow-moving"];
const REASONS = ["Stock count correction", "New stock received", "Damaged items", "Opening stock", "Lost / stolen"];

export default function Inventory() {
  const [tab, setTab] = useState("stock");
  return (
    <>
      <PageHead title="Inventory" subtitle="Stock on hand by branch, with health status from recent demand." />
      <div className="tabs">
        <button className={`tab ${tab === "stock" ? "active" : ""}`} onClick={() => setTab("stock")}>Stock levels</button>
        <button className={`tab ${tab === "log" ? "active" : ""}`} onClick={() => setTab("log")}>Adjustment log</button>
      </div>
      {tab === "stock" ? <StockTable /> : <AdjustLog />}
    </>
  );
}

function StockTable() {
  const toast = useToast();
  const stores = useData(() => api("/api/stores"));
  const [storeId, setStoreId] = useState("");
  const [status, setStatus] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [adjust, setAdjust] = useState(null);
  const q = new URLSearchParams({ page, page_size: 25, ...(storeId && { store_id: storeId }), ...(status && { status }), ...(search && { search }) });
  const { data, error, loading, reload } = useData(() => api(`/api/inventory?${q}`), [storeId, status, search, page]);

  return (
    <>
      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <div className="row">
          <select className="input" style={{ width: 220 }} value={storeId} onChange={(e) => { setStoreId(e.target.value); setPage(1); }}>
            <option value="">All stores</option>
            {stores.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
          <input className="input" style={{ width: 260 }} placeholder="Search product or SKU" value={search}
            onChange={(e) => { setSearch(e.target.value); setPage(1); }} />
          <div style={{ flex: 1 }} />
          {data && STATUSES.slice(1).map((s) => (
            <button key={s} className={`btn sm ${status === s ? "primary" : ""}`} onClick={() => { setStatus(status === s ? "" : s); setPage(1); }}>
              {s} <span className="muted" style={{ color: status === s ? "#fff" : undefined }}>{data.summary[s] || 0}</span>
            </button>
          ))}
        </div>
      </div>
      {error && <ErrorBox error={error} />}
      <div className="card">
        {loading && !data ? <Loading /> : data?.rows.length === 0 ? (
          <Empty icon="📦" title="No stock records">Add products, then use “Adjust” to set opening stock.</Empty>
        ) : data && (
          <>
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>Product</th><th>Size</th><th>Branch</th><th className="right">Price</th><th className="right">In stock</th><th className="right">Avg weekly demand</th><th className="right">Weeks of cover</th><th>Status</th><th></th></tr></thead>
                <tbody>
                  {data.rows.map((r) => (
                    <tr key={`${r.store_id}-${r.variant_id}`}>
                      <td><div style={{ fontWeight: 600 }}>{r.product_name}</div><div className="small muted">{r.sku}</div></td>
                      <td>{r.size || "-"}</td>
                      <td>{r.store_name}</td>
                      <td className="right num">{rs(r.price)}</td>
                      <td className="right num" style={{ fontWeight: 650 }}>{r.quantity}</td>
                      <td className="right num">{r.weekly_demand}</td>
                      <td className="right num">{r.weeks_of_cover ?? "-"}</td>
                      <td><Badge>{r.status}</Badge></td>
                      <td className="right"><button className="btn sm" onClick={() => setAdjust(r)}>Adjust</button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pager page={data.page} pageSize={data.page_size} total={data.total} onPage={setPage} />
          </>
        )}
      </div>
      <AddStock stores={stores.data || []} onDone={reload} />
      {adjust && <AdjustModal row={adjust} onClose={() => setAdjust(null)} onDone={() => { setAdjust(null); reload(); toast("Stock updated"); }} />}
    </>
  );
}

function AddStock({ stores, onDone }) {
  const [open, setOpen] = useState(false);
  const variants = useData(() => (open ? api("/api/products/variants") : Promise.resolve([])), [open]);
  const [f, setF] = useState({ store_id: "", variant_id: "" });
  return (
    <div style={{ marginTop: 12 }}>
      <button className="btn" onClick={() => setOpen(true)}>+ Set stock for an item not listed</button>
      {open && (
        <Modal title="Set stock" onClose={() => setOpen(false)}>
          <div className="stack">
            <Field label="Store">
              <select className="input" value={f.store_id} onChange={(e) => setF({ ...f, store_id: e.target.value })}>
                <option value="">Select</option>
                {stores.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select>
            </Field>
            <Field label="Product / size">
              <select className="input" value={f.variant_id} onChange={(e) => setF({ ...f, variant_id: e.target.value })}>
                <option value="">Select</option>
                {(variants.data || []).map((v) => <option key={v.id} value={v.id}>{v.product_name} · {v.size} · {v.sku}</option>)}
              </select>
            </Field>
            {f.store_id && f.variant_id && (
              <AdjustForm row={{ store_id: Number(f.store_id), variant_id: Number(f.variant_id), quantity: 0 }}
                onDone={() => { setOpen(false); onDone(); }} />
            )}
          </div>
        </Modal>
      )}
    </div>
  );
}

function AdjustModal({ row, onClose, onDone }) {
  return (
    <Modal title={`Adjust stock · ${row.product_name} (${row.size})`} onClose={onClose}>
      <p className="muted" style={{ marginBottom: 14 }}>{row.store_name} · current quantity <b>{row.quantity}</b></p>
      <AdjustForm row={row} onDone={onDone} />
    </Modal>
  );
}

function AdjustForm({ row, onDone }) {
  const toast = useToast();
  const [qty, setQty] = useState(String(row.quantity));
  const [preset, setPreset] = useState("");
  const [custom, setCustom] = useState("");
  const reason = preset === "other" ? custom : preset;
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  async function save(e) {
    e.preventDefault();
    const n = Number(qty);
    if (!Number.isInteger(n) || n < 0) return setErr("Quantity must be a whole number, zero or more.");
    setBusy(true);
    try {
      await api("/api/inventory/adjust", { method: "POST", body: { store_id: row.store_id, variant_id: row.variant_id, new_quantity: n, reason } });
      onDone();
    } catch (e2) {
      setErr(e2.message);
      toast(e2.message, "error");
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="stack" onSubmit={save}>
      <Field label="New quantity on hand">
        <input className="input" type="number" min="0" value={qty} onChange={(e) => setQty(e.target.value)} required />
      </Field>
      <Field label="Reason" hint="Required. Every adjustment is recorded in the log.">
        <select className="input" value={preset} onChange={(e) => setPreset(e.target.value)}>
          <option value="">Select a reason</option>
          {REASONS.map((r) => <option key={r}>{r}</option>)}
          <option value="other">Other...</option>
        </select>
      </Field>
      {preset === "other" && (
        <input className="input" placeholder="Describe the reason" value={custom} onChange={(e) => setCustom(e.target.value)} />
      )}
      {err && <div className="small" style={{ color: "var(--danger)" }}>{err}</div>}
      <button className="btn primary" disabled={busy || reason.trim().length < 3}>Save adjustment</button>
    </form>
  );
}

function AdjustLog() {
  const [page, setPage] = useState(1);
  const { data, error, loading } = useData(() => api(`/api/inventory/adjustments?page=${page}`), [page]);
  if (error) return <ErrorBox error={error} />;
  return (
    <div className="card">
      {loading && !data ? <Loading /> : data.rows.length === 0 ? <Empty title="No adjustments yet" /> : (
        <>
          <table className="table">
            <thead><tr><th>When</th><th>Item</th><th>Branch</th><th className="right">Before</th><th className="right">After</th><th className="right">Change</th><th>Reason</th><th>By</th></tr></thead>
            <tbody>
              {data.rows.map((a) => (
                <tr key={a.id}>
                  <td className="nowrap">{fmtDate(a.created_at, true)}</td>
                  <td><div style={{ fontWeight: 600 }}>{a.product_name}</div><div className="small muted">{a.sku}</div></td>
                  <td>{a.store_name}</td>
                  <td className="right num">{a.old_quantity}</td>
                  <td className="right num">{a.new_quantity}</td>
                  <td className="right num" style={{ color: a.change < 0 ? "var(--danger)" : "var(--ok)", fontWeight: 650 }}>{a.change > 0 ? "+" : ""}{a.change}</td>
                  <td>{a.reason}</td>
                  <td>{a.user_name}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <Pager page={data.page} pageSize={data.page_size} total={data.total} onPage={setPage} />
        </>
      )}
    </div>
  );
}
