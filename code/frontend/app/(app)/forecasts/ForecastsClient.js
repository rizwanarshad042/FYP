"use client";

import { useState } from "react";
import { CartesianGrid, ComposedChart, Area, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, fmtDate } from "@/lib/api";
import { useAuth } from "@/components/AuthProvider";
import { Alert, Badge, Empty, ErrorBox, Loading, Modal, PageHead, Pager, useData } from "@/components/ui";
import ForecastRunner from "@/components/ForecastRunner";

const DEMAND_PATTERN_LABELS = {
  smooth: "Steady",
  intermittent: "Occasional",
  erratic: "Variable",
  lumpy: "Unpredictable",
};

const DEMAND_PATTERN_TONES = {
  smooth: "ok",
  intermittent: "info",
  erratic: "warn",
  lumpy: "danger",
};

function demandPatternLabel(pattern) {
  return DEMAND_PATTERN_LABELS[pattern] || pattern || "Unknown";
}

export default function ForecastsClient() {
  const { user } = useAuth();
  const stores = useData(() => api("/api/stores"));
  const [storeId, setStoreId] = useState("");
  const [search, setSearch] = useState("");
  const [patternSortDirection, setPatternSortDirection] = useState(null);
  const [page, setPage] = useState(1);
  const [detail, setDetail] = useState(null);
  const q = new URLSearchParams({ page, ...(storeId && { store_id: storeId }), ...(search && { search }) });
  const { data, error, loading, reload } = useData(() => api(`/api/forecasts?${q}`), [storeId, search, page]);
  const job = useData(() => api("/api/forecasts/jobs/latest").catch(() => null), [data]);

  if (error) return <><PageHead title="Demand forecast" /><ErrorBox error={error} /></>;
  const rows = data?.rows ? [...data.rows] : [];
  if (patternSortDirection) {
    rows.sort((left, right) => {
      const comparison = demandPatternLabel(left.demand_class).localeCompare(demandPatternLabel(right.demand_class));
      return patternSortDirection === "asc" ? comparison : -comparison;
    });
  }
  const m = job.data?.metrics;

  return (
    <>
      <PageHead title="Demand forecast" subtitle="Review forecast risk and demand patterns by product and branch.">
        {user.role === "owner" && <ForecastRunner onDone={reload} />}
      </PageHead>
      {m?.model && (
        <div className="row small muted" style={{ marginBottom: 12 }}>
          <Badge tone="primary">{m.model}</Badge>
          <span>{m.series} series · {m.history_weeks} weeks of history · forecast from week of {fmtDate(m.origin_week)}</span>
          {m.classes && Object.entries(m.classes).map(([k, v]) => (
            <Badge key={k} tone={DEMAND_PATTERN_TONES[k]}>{`${demandPatternLabel(k)}: ${v}`}</Badge>
          ))}
        </div>
      )}
      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <div className="row">
          <select className="input" style={{ width: 220 }} value={storeId} onChange={(e) => { setStoreId(e.target.value); setPage(1); }}>
            <option value="">All stores</option>
            {stores.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
          <input className="input" style={{ width: 260 }} placeholder="Search product or SKU" value={search} onChange={(e) => { setSearch(e.target.value); setPage(1); }} />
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
                    <th className="right">90% upper</th><th className="right">In stock</th><th>Model</th>
                    <th aria-sort={patternSortDirection ? (patternSortDirection === "asc" ? "ascending" : "descending") : "none"}>
                      <div className="pattern-sort">
                        <span>Pattern</span>
                        <button
                          className="btn ghost sm pattern-sort-button"
                          type="button"
                          aria-label={`Sort by pattern ${patternSortDirection === "asc" ? "descending" : "ascending"}`}
                          onClick={() => setPatternSortDirection((direction) => direction === "asc" ? "desc" : "asc")}
                        >
                          {patternSortDirection === "asc" ? "↑" : patternSortDirection === "desc" ? "↓" : "↕"}
                        </button>
                      </div>
                    </th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={`${r.store_id}-${r.variant_id}`}>
                      <td><div style={{ fontWeight: 600 }}>{r.product_name}</div><div className="small muted">{r.sku} · size {r.size}</div></td>
                      <td>{r.store_name}</td>
                      <td className="right num">{r.total_q90.toFixed(0)}</td>
                      <td className="right num" style={{ color: r.cover_gap < 0 ? "var(--danger)" : undefined, fontWeight: 650 }}>{r.stock}</td>
                      <td>{r.model.startsWith("LightGBM") ? "LightGBM" : "Moving avg"}{r.provisional && <> <Badge tone="warn">provisional</Badge></>}</td>
                      <td><Badge tone={DEMAND_PATTERN_TONES[r.demand_class]}>{demandPatternLabel(r.demand_class)}</Badge></td>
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
      {detail && <Detail row={detail} onClose={() => setDetail(null)} />}
    </>
  );
}

function Detail({ row, onClose }) {
  const { data, loading } = useData(() => api(`/api/forecasts/series?store_id=${row.store_id}&variant_id=${row.variant_id}`), [row]);
  const pattern = demandPatternLabel(data?.demand_class);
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
            <span>Model: <b>{data.model}</b></span><span>· Demand pattern: <b>{pattern}</b></span>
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
