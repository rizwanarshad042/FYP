"use client";

import Link from "next/link";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis, Area, AreaChart } from "recharts";
import { api, fmtDate, rs, timeAgo } from "@/lib/api";
import { Alert, Badge, Empty, ErrorBox, Loading, PageHead, Stat, useData } from "@/components/ui";
import { useAuth } from "@/components/AuthProvider";

const HEALTH = [
  ["Healthy", "#2f9e7f"],
  ["Low stock", "#e0a526"],
  ["Out of stock", "#d9622b"],
  ["Slow-moving", "#5b7fd6"],
];

export default function Dashboard() {
  const { user } = useAuth();
  const { data, error, loading } = useData(() => api("/api/dashboard"));
  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  const k = data.kpis;
  const paid = data.plan === "paid";

  return (
    <>
      <PageHead title={`Good day, ${user.name.split(" ")[0]}`} subtitle={user.role === "manager" ? `${user.store_name} overview` : "Here is how your branches are doing."}>
        <Link className="btn primary" href="/pos">+ New sale</Link>
        {user.role === "owner" && <Link className="btn" href="/upload">Upload sales</Link>}
      </PageHead>

      {data.alerts.length > 0 && (
        <div className="stack" style={{ marginBottom: 16 }}>
          {data.alerts.map((a, i) => (
            <Alert key={i} level={a.level}>
              <span style={{ flex: 1 }}>{a.text}</span>
              {a.level === "upgrade" && user.role === "owner" && <Link className="btn primary sm" href="/subscription">Upgrade</Link>}
              {!data.has_data && a.level === "info" && <Link className="btn sm" href="/pos">Record a sale</Link>}
            </Alert>
          ))}
        </div>
      )}

      <div className="grid g4" style={{ marginBottom: 16 }}>
        <Stat label="Sales this month" value={rs(k.sales_this_month)}
          sub={k.sales_change_pct === null ? "No sales last month to compare" :
            `${k.sales_change_pct >= 0 ? "▲" : "▼"} ${Math.abs(k.sales_change_pct)}% vs same point last month`} />
        <Stat tone="danger" label="Items at risk of stockout" value={k.stockout_risk} sub="Out of / low on stock with demand" />
        <Stat tone="warn" label="Items at risk of dead stock" value={k.dead_stock_risk} sub="Slow-moving stock" />
        {paid ? (
          <Stat tone="info" label="Open recommendations" value={k.open_recommendations}
            sub={k.potential_impact ? `${rs(k.potential_impact)} potential impact` : "Run a forecast to generate"} />
        ) : (
          <div className="card stat info">
            <div className="label">Open recommendations</div>
            <div className="value">🔒</div>
            <div className="sub muted">Available on the Growth plan</div>
          </div>
        )}
      </div>

      <div className="grid g-2-1" style={{ marginBottom: 16 }}>
        <div className="card">
          <div className="card-head"><h2>Weekly sales</h2><span className="muted small">last 12 weeks</span></div>
          <div className="card-body" style={{ height: 260 }}>
            {data.sales_trend.length ? (
              <ResponsiveContainer>
                <AreaChart data={data.sales_trend} margin={{ left: 10, right: 10, top: 10 }}>
                  <defs>
                    <linearGradient id="g" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="#1f6f63" stopOpacity={0.35} />
                      <stop offset="100%" stopColor="#1f6f63" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid stroke="#eef2f1" vertical={false} />
                  <XAxis dataKey="week" tickFormatter={(w) => fmtDate(w).slice(0, 6)} fontSize={12} />
                  <YAxis tickFormatter={(v) => `${Math.round(v / 1000)}k`} fontSize={12} width={40} />
                  <Tooltip formatter={(v) => rs(v)} labelFormatter={(w) => `Week of ${fmtDate(w)}`} />
                  <Area type="monotone" dataKey="sales" stroke="#1f6f63" strokeWidth={2} fill="url(#g)" />
                </AreaChart>
              </ResponsiveContainer>
            ) : <Empty icon="📉" title="No sales in the last 12 weeks" />}
          </div>
        </div>
        <div className="card">
          <div className="card-head"><h2>Recent sales</h2><Link href="/sales" className="small">View all</Link></div>
          <div className="card-body">
            {data.recent_sales.length === 0 ? <Empty title="No sales yet" /> : (
              <table className="table">
                <tbody>
                  {data.recent_sales.map((s) => (
                    <tr key={s.id}>
                      <td>
                        <div style={{ fontWeight: 600 }}>#{s.id} · {s.store_name}</div>
                        <div className="small muted">{timeAgo(s.sale_date)} · {s.source}</div>
                      </td>
                      <td className="right num" style={{ fontWeight: 650 }}>{rs(s.total_amount)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      </div>

      <div className="grid g2" style={{ marginBottom: 16 }}>
        <div className="card">
          <div className="card-head"><h2>Inventory health by branch</h2><Link href="/inventory" className="small">Inventory</Link></div>
          <div className="card-body" style={{ height: 260 }}>
            {data.inventory_health.length ? (
              <ResponsiveContainer>
                <BarChart data={data.inventory_health} layout="vertical" margin={{ left: 30, right: 10 }}>
                  <CartesianGrid stroke="#eef2f1" horizontal={false} />
                  <XAxis type="number" fontSize={12} allowDecimals={false} />
                  <YAxis type="category" dataKey="store" fontSize={12} width={120} />
                  <Tooltip />
                  <Legend wrapperStyle={{ fontSize: 12 }} />
                  {HEALTH.map(([key, color]) => <Bar key={key} dataKey={key} stackId="a" fill={color} />)}
                </BarChart>
              </ResponsiveContainer>
            ) : <Empty icon="📦" title="No stock recorded yet" />}
          </div>
        </div>
        <div className="card">
          <div className="card-head"><h2>Top products</h2><span className="muted small">last 30 days</span></div>
          <div className="card-body">
            {data.top_products.length === 0 ? <Empty title="No recent sales" /> : (
              <table className="table">
                <thead><tr><th>Product</th><th className="right">Units</th><th className="right">Revenue</th></tr></thead>
                <tbody>
                  {data.top_products.map((p) => (
                    <tr key={p.name}><td>{p.name}</td><td className="right num">{p.units}</td><td className="right num">{rs(p.revenue)}</td></tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      </div>

      <div className="grid g2">
        <RiskTable title="Stockout risk" rows={data.stockout_items} empty="No stockout risks right now" />
        <RiskTable title="Dead stock risk" rows={data.dead_stock_items} empty="No slow-moving stock" />
      </div>
    </>
  );
}

function RiskTable({ title, rows, empty }) {
  return (
    <div className="card">
      <div className="card-head"><h2>{title}</h2></div>
      <div className="card-body">
        {rows.length === 0 ? <Empty icon="✅" title={empty} /> : (
          <table className="table">
            <thead><tr><th>Item</th><th>Branch</th><th className="right">Stock</th><th className="right">Weekly demand</th><th>Status</th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={`${r.store_id}-${r.variant_id}`}>
                  <td><div style={{ fontWeight: 600 }}>{r.product_name}</div><div className="small muted">{r.sku} · size {r.size}</div></td>
                  <td>{r.store_name}</td>
                  <td className="right num">{r.quantity}</td>
                  <td className="right num">{r.weekly_demand}</td>
                  <td><Badge>{r.status}</Badge></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
