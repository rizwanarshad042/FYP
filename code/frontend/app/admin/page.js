"use client";

import { useState } from "react";
import { api, fmtDate } from "@/lib/api";
import { Badge, Empty, ErrorBox, Loading, PageHead, Stat, useData, useToast } from "@/components/ui";

export default function AdminTenants() {
  const toast = useToast();
  const [search, setSearch] = useState("");
  const tenants = useData(() => api(`/api/admin/tenants?search=${encodeURIComponent(search)}`), [search]);
  const stats = useData(() => api("/api/admin/stats"), [tenants.data]);

  async function toggle(t) {
    const action = t.status === "active" ? "suspend" : "reactivate";
    if (action === "suspend" && !confirm(`Suspend ${t.business_name}? Its users will not be able to log in.`)) return;
    try {
      await api(`/api/admin/tenants/${t.id}/${action}`, { method: "POST" });
      toast(`${t.business_name} ${action === "suspend" ? "suspended" : "reactivated"}`);
      tenants.reload();
    } catch (e) { toast(e.message, "error"); }
  }

  return (
    <>
      <PageHead title="Tenants" subtitle="Businesses using StockSense. Administrators manage accounts and plans and never see sales data." />
      {stats.data && (
        <div className="grid g4" style={{ marginBottom: 16 }}>
          <Stat label="Businesses" value={stats.data.tenants} />
          <Stat tone="info" label="Paid plan" value={stats.data.paid} />
          <Stat tone="warn" label="Free plan" value={stats.data.free} />
          <Stat tone="danger" label="Suspended" value={stats.data.suspended} />
        </div>
      )}
      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <input className="input" style={{ width: 300 }} placeholder="Search business name" value={search} onChange={(e) => setSearch(e.target.value)} />
      </div>
      {tenants.error && <ErrorBox error={tenants.error} />}
      <div className="card">
        {tenants.loading && !tenants.data ? <Loading /> : !tenants.data?.length ? <Empty title="No tenants found" /> : (
          <table className="table">
            <thead><tr><th>Business</th><th>Owner</th><th>Plan</th><th className="right">Stores</th><th className="right">Users</th><th>Joined</th><th>Status</th><th></th></tr></thead>
            <tbody>
              {tenants.data.map((t) => (
                <tr key={t.id}>
                  <td style={{ fontWeight: 600 }}>{t.business_name}</td>
                  <td><div>{t.owner_name}</div><div className="small muted">{t.owner_email}</div></td>
                  <td><Badge>{t.plan}</Badge></td>
                  <td className="right">{t.stores}</td>
                  <td className="right">{t.users}</td>
                  <td>{fmtDate(t.created_at)}</td>
                  <td><Badge>{t.status}</Badge></td>
                  <td className="right">
                    <button className={`btn sm ${t.status === "active" ? "danger" : "primary"}`} onClick={() => toggle(t)}>
                      {t.status === "active" ? "Suspend" : "Reactivate"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
