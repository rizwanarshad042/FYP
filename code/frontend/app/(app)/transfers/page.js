"use client";

import { api, fmtDate } from "@/lib/api";
import { useAuth } from "@/components/AuthProvider";
import { Badge, Empty, ErrorBox, Loading, PageHead, useData, useToast } from "@/components/ui";

export default function Transfers() {
  const { user } = useAuth();
  const toast = useToast();
  const transfers = useData(() => api("/api/inventory/transfers"));
  const pos = useData(() => (user.plan === "paid" ? api("/api/recommendations/purchase-orders") : Promise.resolve([])));

  async function act(url, msg) {
    try {
      await api(url, { method: "POST" });
      toast(msg);
      transfers.reload();
      pos.reload();
    } catch (e) { toast(e.message, "error"); }
  }

  return (
    <>
      <PageHead title="Transfers & purchase orders" subtitle="Approved stock moves between branches, and supplier orders created from reorder advice." />
      {transfers.error && <ErrorBox error={transfers.error} />}
      <div className="card" style={{ marginBottom: 16 }}>
        <div className="card-head"><h2>Stock transfers</h2></div>
        <div className="card-body">
          {transfers.loading && !transfers.data ? <Loading /> : !transfers.data?.length ? (
            <Empty icon="⇄" title="No transfers yet">Approve a redistribution recommendation to create one.</Empty>
          ) : (
            <table className="table">
              <thead><tr><th>#</th><th>Item</th><th>From</th><th>To</th><th className="right">Qty</th><th>Status</th><th>Created</th><th></th></tr></thead>
              <tbody>
                {transfers.data.map((t) => (
                  <tr key={t.id}>
                    <td>#{t.id}</td>
                    <td><div style={{ fontWeight: 600 }}>{t.product_name}</div><div className="small muted">{t.sku}</div></td>
                    <td>{t.from_store}</td>
                    <td>{t.to_store}</td>
                    <td className="right num">{t.quantity}</td>
                    <td><Badge>{t.status}</Badge></td>
                    <td>{fmtDate(t.created_at, true)}{t.completed_at && <div className="small muted">done {fmtDate(t.completed_at, true)}</div>}</td>
                    <td className="right nowrap">
                      {t.status === "pending" && (user.role === "owner" || user.store_id === t.to_store_id) && (
                        <button className="btn primary sm" onClick={() => act(`/api/inventory/transfers/${t.id}/complete`, "Transfer completed - stock updated at both branches")}>Confirm received</button>
                      )}{" "}
                      {t.status === "pending" && user.role === "owner" && (
                        <button className="btn sm" onClick={() => act(`/api/inventory/transfers/${t.id}/cancel`, "Transfer cancelled")}>Cancel</button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
      {user.plan === "paid" && (
        <div className="card">
          <div className="card-head"><h2>Purchase orders</h2></div>
          <div className="card-body">
            {!pos.data?.length ? <Empty icon="📥" title="No purchase orders">Created when you action a reorder recommendation.</Empty> : (
              <table className="table">
                <thead><tr><th>#</th><th>Item</th><th>Store</th><th className="right">Qty</th><th>Status</th><th>Created</th><th></th></tr></thead>
                <tbody>
                  {pos.data.map((p) => (
                    <tr key={p.id}>
                      <td>#{p.id}</td>
                      <td><div style={{ fontWeight: 600 }}>{p.product_name}</div><div className="small muted">{p.sku}</div></td>
                      <td>{p.store_name}</td>
                      <td className="right num">{p.quantity}</td>
                      <td><Badge>{p.status}</Badge></td>
                      <td>{fmtDate(p.created_at, true)}</td>
                      <td className="right">
                        {p.status === "open" && user.role === "owner" && (
                          <button className="btn sm primary" onClick={() => act(`/api/recommendations/purchase-orders/${p.id}/receive`, "Stock received")}>Mark received</button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}
    </>
  );
}
