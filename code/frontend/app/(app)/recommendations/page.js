"use client";

import { useState } from "react";
import Link from "next/link";
import { api, fmtDate, rs } from "@/lib/api";
import { useAuth } from "@/components/AuthProvider";
import { Badge, Empty, ErrorBox, Loading, Modal, PageHead, Pager, useData, useToast } from "@/components/ui";
import ForecastRunner from "@/components/ForecastRunner";

const TABS = [["", "All"], ["redistribution", "Redistribution"], ["markdown", "Markdown"], ["reorder", "Reorder"]];
const ACTION = { redistribution: "Approve transfer", markdown: "Apply discount", reorder: "Create purchase order" };
const ICON = { redistribution: "⇄", markdown: "🏷", reorder: "📥" };

export default function Recommendations() {
  const { user } = useAuth();
  const toast = useToast();
  const [type, setType] = useState("");
  const [status, setStatus] = useState("pending");
  const [page, setPage] = useState(1);
  const [confirm, setConfirm] = useState(null);
  const [busy, setBusy] = useState(false);
  const { data, error, loading, reload } = useData(
    () => api(`/api/recommendations?type=${type}&status=${status}&page=${page}`), [type, status, page]);
  const owner = user.role === "owner";

  async function act(rec, action, quantity) {
    setBusy(true);
    try {
      const res = await api(`/api/recommendations/${rec.id}/${action}`, { method: "POST", body: quantity ? { quantity } : {} });
      if (action === "dismiss") toast("Recommendation dismissed");
      else if (rec.type === "redistribution") toast(`Transfer #${res.transfer_id} created - confirm receipt on the Transfers page`);
      else if (rec.type === "markdown") toast(`New price ${rs(res.new_price)} (was ${rs(res.old_price)})`);
      else toast(`Purchase order #${res.purchase_order_id} created`);
      setConfirm(null);
      reload();
    } catch (e) {
      toast(e.message, "error");
    } finally {
      setBusy(false);
    }
  }

  if (error) return <><PageHead title="Recommendations" /><ErrorBox error={error} /></>;

  return (
    <>
      <PageHead title="Recommendations" subtitle="What to move, discount or reorder. Each one is explained, with its estimated rupee impact.">
        {owner && <ForecastRunner onDone={reload} />}
      </PageHead>
      <div className="tabs">
        {TABS.map(([k, label]) => (
          <button key={k} className={`tab ${type === k ? "active" : ""}`} onClick={() => { setType(k); setPage(1); }}>
            {label}
            {data && <span className="count">{k ? data.counts[k] : Object.values(data.counts).reduce((a, b) => a + b, 0)}</span>}
          </button>
        ))}
        <div style={{ flex: 1 }} />
        <select className="input" style={{ width: 160, height: 34, alignSelf: "center" }} value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
          <option value="pending">Open</option><option value="actioned">Actioned</option><option value="dismissed">Dismissed</option>
        </select>
      </div>
      <div className="card">
        {loading && !data ? <Loading /> : data.rows.length === 0 ? (
          <Empty icon="💡" title={status === "pending" ? "No open recommendations" : "Nothing here yet"}>
            {status === "pending" && "Run a forecast after recording or uploading sales. Recommendations appear when stock and demand are out of balance."}
          </Empty>
        ) : (
          <>
            {data.rows.map((r) => (
              <div key={r.id} className="rec">
                <div>
                  <div className="row" style={{ gap: 8 }}>
                    <span style={{ fontSize: 18 }}>{ICON[r.type]}</span>
                    <Badge tone={r.type === "redistribution" ? "primary" : r.type === "markdown" ? "info" : "warn"}>{r.type}</Badge>
                    <span className="rec-title">{title(r)}</span>
                  </div>
                  <p className="rec-expl">{r.explanation.split(" Main forecast drivers:")[0]}</p>
                  {r.drivers?.length > 0 && (
                    <div className="drivers">
                      <span className="small muted">Forecast drivers:</span>
                      {r.drivers.map((d) => (
                        <span key={d.feature} className={`badge ${d.effect === "up" ? "ok" : "danger"}`}>{d.effect === "up" ? "↑" : "↓"} {d.label}</span>
                      ))}
                    </div>
                  )}
                  <div className="small muted" style={{ marginTop: 8 }}>
                    Created {fmtDate(r.created_at, true)}{r.decided_at && ` · ${r.status} ${fmtDate(r.decided_at, true)} by ${r.decided_by}`}
                  </div>
                </div>
                <div className="rec-side">
                  <div className="small muted">Estimated impact</div>
                  <div className="impact">+{rs(r.estimated_impact)}</div>
                  {r.status === "pending" && owner && (
                    <div className="row" style={{ justifyContent: "flex-end" }}>
                      <button className="btn sm" disabled={busy} onClick={() => act(r, "dismiss")}>Dismiss</button>
                      <button className="btn primary sm" disabled={busy} onClick={() => setConfirm(r)}>{ACTION[r.type]}</button>
                    </div>
                  )}
                  {r.status !== "pending" && <Badge>{r.status}</Badge>}
                </div>
              </div>
            ))}
            <Pager page={data.page} pageSize={data.page_size} total={data.total} onPage={setPage} />
          </>
        )}
      </div>
      {confirm && <ConfirmModal rec={confirm} busy={busy} onClose={() => setConfirm(null)} onConfirm={(q) => act(confirm, "accept", q)} />}
    </>
  );
}

function title(r) {
  const item = `${r.product_name} (size ${r.size || "-"})`;
  if (r.type === "redistribution") return `Move ${r.quantity} × ${item} from ${r.source_store} to ${r.target_store}`;
  if (r.type === "markdown") return `${Math.round(r.suggested_discount * 100)}% off ${item} at ${r.source_store}`;
  return `Reorder ${r.quantity} × ${item} for ${r.source_store}`;
}

function ConfirmModal({ rec, busy, onClose, onConfirm }) {
  const [qty, setQty] = useState(rec.quantity || 1);
  return (
    <Modal title={ACTION[rec.type]} onClose={onClose}
      footer={<>
        <button className="btn" onClick={onClose}>Cancel</button>
        <button className="btn primary" disabled={busy} onClick={() => onConfirm(rec.type === "markdown" ? undefined : Number(qty))}>{ACTION[rec.type]}</button>
      </>}>
      <p style={{ marginBottom: 12, fontWeight: 600 }}>{title(rec)}</p>
      {rec.type === "redistribution" && (
        <div className="stack">
          <p className="muted">A pending stock transfer will be created. Stock moves between branches when the receiving branch confirms receipt on the <Link href="/transfers">Transfers</Link> page. The source stock is checked again now.</p>
          <label className="small" style={{ fontWeight: 600 }}>Quantity to move</label>
          <input className="input" type="number" min="1" value={qty} onChange={(e) => setQty(e.target.value)} />
        </div>
      )}
      {rec.type === "markdown" && (
        <table className="table">
          <tbody>
            <tr><td>Current price</td><td className="right num">{rs(rec.current_price)}</td></tr>
            <tr><td>Discount</td><td className="right num">{Math.round(rec.suggested_discount * 100)}%</td></tr>
            <tr><td><b>New price</b></td><td className="right num"><b>{rs(rec.new_price)}</b></td></tr>
            <tr><td>Unit cost (margin floor)</td><td className="right num">{rs(rec.cost_price)}</td></tr>
          </tbody>
        </table>
      )}
      {rec.type === "reorder" && (
        <div className="stack">
          <p className="muted">A purchase order will be created for {rec.source_store}. Mark it received on the Transfers page to add the stock.</p>
          <label className="small" style={{ fontWeight: 600 }}>Quantity to order</label>
          <input className="input" type="number" min="1" value={qty} onChange={(e) => setQty(e.target.value)} />
        </div>
      )}
    </Modal>
  );
}
