"use client";

import { useState } from "react";
import { api, fmtDate, rs } from "@/lib/api";
import { Badge, Empty, ErrorBox, Loading, Modal, PageHead, Pager, useData } from "@/components/ui";

export default function Sales() {
  const stores = useData(() => api("/api/stores"));
  const [storeId, setStoreId] = useState("");
  const [source, setSource] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState(null);
  const q = new URLSearchParams({ page, ...(storeId && { store_id: storeId }), ...(source && { source }) });
  const { data, error, loading } = useData(() => api(`/api/sales?${q}`), [storeId, source, page]);

  return (
    <>
      <PageHead title="Sales" subtitle="Every sale recorded at the POS or imported from uploads." />
      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <div className="row">
          <select className="input" style={{ width: 220 }} value={storeId} onChange={(e) => { setStoreId(e.target.value); setPage(1); }}>
            <option value="">All stores</option>
            {stores.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
          <select className="input" style={{ width: 160 }} value={source} onChange={(e) => { setSource(e.target.value); setPage(1); }}>
            <option value="">All sources</option><option value="POS">POS</option><option value="Upload">Upload</option>
          </select>
        </div>
      </div>
      {error && <ErrorBox error={error} />}
      <div className="card">
        {loading && !data ? <Loading /> : data.rows.length === 0 ? <Empty icon="🧾" title="No sales recorded" /> : (
          <>
            <table className="table">
              <thead><tr><th>Sale</th><th>Date</th><th>Branch</th><th>Source</th><th>By</th><th className="right">Units</th><th className="right">Total</th><th></th></tr></thead>
              <tbody>
                {data.rows.map((s) => (
                  <tr key={s.id}>
                    <td style={{ fontWeight: 600 }}>#{s.id}</td>
                    <td>{fmtDate(s.sale_date, true)}</td>
                    <td>{s.store_name}</td>
                    <td><Badge tone={s.source === "POS" ? "primary" : "info"}>{s.source}</Badge></td>
                    <td>{s.user_name || "-"}</td>
                    <td className="right num">{s.units}</td>
                    <td className="right num" style={{ fontWeight: 650 }}>{rs(s.total_amount)}</td>
                    <td className="right"><button className="btn sm" onClick={() => setOpen(s.id)}>View</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
            <Pager page={data.page} pageSize={data.page_size} total={data.total} onPage={setPage} />
          </>
        )}
      </div>
      {open && <SaleModal id={open} onClose={() => setOpen(null)} />}
    </>
  );
}

function SaleModal({ id, onClose }) {
  const { data } = useData(() => api(`/api/sales/${id}`), [id]);
  return (
    <Modal title={`Sale #${id}`} onClose={onClose}>
      {!data ? <Loading /> : (
        <>
          <p className="muted" style={{ marginBottom: 10 }}>{fmtDate(data.sale_date, true)} · {data.source}</p>
          <table className="table">
            <thead><tr><th>Item</th><th className="right">Qty</th><th className="right">Price</th><th className="right">Total</th></tr></thead>
            <tbody>
              {data.items.map((i, k) => (
                <tr key={k}>
                  <td><div style={{ fontWeight: 600 }}>{i.product_name}</div><div className="small muted">{i.sku} · size {i.size}</div></td>
                  <td className="right num">{i.quantity}{i.quantity < 0 && <> <Badge tone="warn">return</Badge></>}</td>
                  <td className="right num">{rs(i.unit_price)}</td>
                  <td className="right num">{rs(i.line_total)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="total-row"><span>Total</span><span>{rs(data.total_amount)}</span></div>
        </>
      )}
    </Modal>
  );
}
