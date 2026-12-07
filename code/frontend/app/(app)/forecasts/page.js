"use client";

import { useState } from "react";
import { CartesianGrid, ComposedChart, Area, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, fmtDate } from "@/lib/api";
import { useAuth } from "@/components/AuthProvider";
import { Alert, Badge, Empty, ErrorBox, Loading, Modal, PageHead, Pager, useData } from "@/components/ui";
import ForecastRunner from "@/components/ForecastRunner";

export default function Forecasts() {
  const { user } = useAuth();
  const stores = useData(() => api("/api/stores"));
  const [storeId, setStoreId] = useState("");
  const [search, setSearch] = useState("");
  const [horizon, setHorizon] = useState("weekly");
  const [page, setPage] = useState(1);
  const [detail, setDetail] = useState(null);
  const q = new URLSearchParams({ horizon, page, ...(storeId && { store_id: storeId }), ...(search && { search }) });
  const { data, error, loading, reload } = useData(() => api(`/api/forecasts?${q}`), [storeId, search, horizon, page]);
  const job = useData(() => api("/api/forecasts/jobs/latest").catch(() => null), [data]);

  if (error) return <><PageHead title="Demand forecast" /><ErrorBox error={error} /></>;
  const weeks = data?.rows?.[0]?.steps || [];
  const m = job.data?.metrics;

  return (
    <>
      <PageHead title="Demand forecast" subtitle="Expected units sold per size and branch over the next 4 weeks, with a 90% upper estimate for safety stock.">
        {user.role === "owner" && <ForecastRunner onDone={reload} />}
      </PageHead>
      {m?.model && (
        <div className="row small muted" style={{ marginBottom: 12 }}>
          <Badge tone="primary">{m.model}</Badge>
          <span>{m.series} series · {m.history_weeks} weeks of history · forecast from week of {fmtDate(m.origin_week)}</span>
          {m.classes && Object.entries(m.classes).map(([k, v]) => <Badge key={k}>{`${k}: ${v}`}</Badge>)}
        </div>
      )}
      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <div className="row">
          <select className="input" style={{ width: 220 }} value={storeId} onChange={(e) => { setStoreId(e.target.value); setPage(1); }}>
            <option value="">All stores</option>
            {stores.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
          <input className="input" style={{ width: 260 }} placeholder="Search product or SKU" value={search} onChange={(e) => { setSearch(e.target.value); setPage(1); }} />
          <div style={{ flex: 1 }} />
          <div className="row" style={{ gap: 4 }}>
            <button className={`btn sm ${horizon === "weekly" ? "primary" : ""}`} onClick={() => setHorizon("weekly")}>Weekly</button>
            <button className={`btn sm ${horizon === "monthly" ? "primary" : ""}`} onClick={() => setHorizon("monthly")}>Next 4 weeks total</button>
          </div>
        </div>
      </div>
      <div className="card" style={{ marginBottom: 16 }}>
        {loading && !data ? <Loading /> : data.rows.length === 0 ? (
          <Empty icon="📈" title={data.message || "No forecasts match"} />
        ) : (
          <>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Product</th><th>Branch</th>
                    {weeks.map((w, i) => <th key={i} className="right">{horizon === "monthly" ? "Next 4 weeks" : `Wk of ${fmtDate(w.period_start).slice(0, 6)}`}</th>)}
                    <th className="right">90% upper</th><th className="right">In stock</th><th>Model</th><th>Pattern</th><th></th>
                  </tr>
                </thead>
                <tbody>
                  {data.rows.map((r) => (
                    <tr key={`${r.store_id}-${r.variant_id}`}>
                      <td><div style={{ fontWeight: 600 }}>{r.product_name}</div><div className="small muted">{r.sku} · size {r.size}</div></td>
                      <td>{r.store_name}</td>
                      {r.steps.map((s, i) => <td key={i} className="right num">{s.predicted.toFixed(1)}</td>)}
                      <td className="right num">{r.total_q90.toFixed(0)}</td>
                      <td className="right num" style={{ color: r.cover_gap < 0 ? "var(--danger)" : undefined, fontWeight: 650 }}>{r.stock}</td>
                      <td>{r.model.startsWith("LightGBM") ? "LightGBM" : "Moving avg"}{r.provisional && <> <Badge tone="warn">provisional</Badge></>}</td>
                      <td><Badge>{r.demand_class}</Badge></td>
                      <td className="right"><button className="btn sm" onClick={() => setDetail(r)}>Details</button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pager page={data.page} pageSize={data.page_size} total={data.total} onPage={setPage} />
          </>
        )}
      </div>
      {m?.evaluation && Object.keys(m.evaluation).length > 0 && !m.evaluation.error && <Evaluation ev={m.evaluation} />}
      {detail && <Detail row={detail} onClose={() => setDetail(null)} />}
    </>
  );
}

function Evaluation({ ev }) {
  const rows = Object.entries(ev).sort((a, b) => (a[1].WAPE ?? 9) - (b[1].WAPE ?? 9));
  const f = (v) => (v === null || v === undefined ? "-" : v.toFixed(3));
  return (
    <div className="card">
      <div className="card-head"><h2>Model accuracy on your data</h2><span className="small muted">Last 4 weeks held out · lower is better · MAPE on non-zero weeks only</span></div>
      <div className="card-body">
        <table className="table">
          <thead><tr><th>Model</th><th className="right">RMSE</th><th className="right">MAE</th><th className="right">WAPE</th><th className="right">MAPE</th></tr></thead>
          <tbody>
            {rows.map(([name, v], i) => (
              <tr key={name} style={i === 0 ? { background: "var(--primary-50)" } : undefined}>
                <td style={{ fontWeight: i === 0 ? 700 : 400 }}>{name}{i === 0 && " ★"}</td>
                <td className="right num">{f(v.RMSE)}</td><td className="right num">{f(v.MAE)}</td>
                <td className="right num">{f(v.WAPE)}</td><td className="right num">{f(v.MAPE)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Detail({ row, onClose }) {
  const { data, loading } = useData(() => api(`/api/forecasts/series?store_id=${row.store_id}&variant_id=${row.variant_id}`), [row]);
  const chart = data ? [
    ...data.history.map((h) => ({ week: h.week, actual: h.actual })),
    ...data.forecast.map((f) => ({ week: f.week, forecast: f.predicted, band: [f.predicted, f.q90] })),
  ] : [];
  return (
    <Modal wide title={`${row.product_name} · size ${row.size} · ${row.store_name}`} onClose={onClose}>
      {loading || !data ? <Loading /> : (
        <div className="stack">
          {data.provisional && <Alert level="warning">Provisional forecast: this item has less than 26 weeks of history here, so treat it as a rough guide.</Alert>}
          <div style={{ height: 300 }}>
            <ResponsiveContainer>
              <ComposedChart data={chart} margin={{ top: 10, right: 10 }}>
                <CartesianGrid stroke="#eef2f1" vertical={false} />
                <XAxis dataKey="week" tickFormatter={(w) => fmtDate(w).slice(0, 6)} fontSize={12} />
                <YAxis fontSize={12} width={36} allowDecimals={false} />
                <Tooltip labelFormatter={(w) => `Week of ${fmtDate(w)}`} formatter={(v) => (Array.isArray(v) ? `${v[0].toFixed(1)} - ${v[1].toFixed(1)}` : Number(v).toFixed(1))} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                <Area dataKey="band" name="Forecast to 90% upper" fill="#2a9d8a" fillOpacity={0.15} stroke="none" />
                <Line dataKey="actual" name="Actual units sold" stroke="#5f6f6b" strokeWidth={2} dot={{ r: 2 }} />
                <Line dataKey="forecast" name="Forecast" stroke="#1f6f63" strokeWidth={2.5} strokeDasharray="5 4" dot={{ r: 3 }} />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
          <div className="row small muted">
            <span>Model: <b>{data.model}</b></span><span>· Demand pattern: <b>{data.demand_class}</b></span>
          </div>
          {data.drivers.length > 0 && (
            <div>
              <h3 style={{ marginBottom: 8 }}>What drives next week's forecast</h3>
              <div className="drivers">
                {data.drivers.map((d) => (
                  <span key={d.feature} className={`badge ${d.effect === "up" ? "ok" : "danger"}`}>
                    {d.effect === "up" ? "↑ raises" : "↓ lowers"}: {d.label}
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}
