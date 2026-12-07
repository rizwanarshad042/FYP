"use client";

import { useState } from "react";
import { api, fmtNum } from "@/lib/api";
import { Badge, Empty, ErrorBox, Field, Loading, Modal, PageHead, useData, useToast } from "@/components/ui";

export default function Stores() {
  const toast = useToast();
  const { data, error, loading, reload } = useData(() => api("/api/stores?include_archived=true"));
  const [edit, setEdit] = useState(null);

  async function remove(s) {
    if (!confirm(`Remove ${s.name}? A store with sales history is archived, not deleted.`)) return;
    try {
      const r = await api(`/api/stores/${s.id}`, { method: "DELETE" });
      toast(r.message || "Store deleted");
      reload();
    } catch (e) { toast(e.message, "error"); }
  }
  async function restore(s) {
    await api(`/api/stores/${s.id}/restore`, { method: "POST" });
    toast(`${s.name} restored`);
    reload();
  }

  return (
    <>
      <PageHead title="Stores" subtitle="Your branches. Each store keeps its own stock.">
        <button className="btn primary" onClick={() => setEdit({})}>+ Add store</button>
      </PageHead>
      {error && <ErrorBox error={error} />}
      {loading && !data ? <Loading /> : !data?.length ? (
        <div className="card"><Empty icon="🏬" title="No stores yet">Add your first branch to start selling.</Empty></div>
      ) : (
        <div className="grid g3">
          {data.map((s) => (
            <div key={s.id} className="card card-pad stack" style={{ opacity: s.is_active ? 1 : 0.65 }}>
              <div className="row between">
                <h2>{s.name}</h2>
                <Badge tone={s.is_active ? "ok" : ""}>{s.is_active ? "Active" : "Archived"}</Badge>
              </div>
              <div className="muted">{[s.address, s.city].filter(Boolean).join(", ") || "No address"}</div>
              <div className="row small muted">
                <span>{fmtNum(s.units_in_stock)} units in stock</span><span>·</span><span>{s.managers} manager(s)</span>
              </div>
              <div className="row">
                {s.is_active ? (
                  <>
                    <button className="btn sm" onClick={() => setEdit(s)}>Edit</button>
                    <button className="btn sm danger" onClick={() => remove(s)}>Remove</button>
                  </>
                ) : <button className="btn sm" onClick={() => restore(s)}>Restore</button>}
              </div>
            </div>
          ))}
        </div>
      )}
      {edit && <StoreModal store={edit} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); reload(); toast("Store saved"); }} />}
    </>
  );
}

function StoreModal({ store, onClose, onSaved }) {
  const [f, setF] = useState({ name: store.name || "", city: store.city || "", address: store.address || "" });
  const [err, setErr] = useState("");
  async function save(e) {
    e.preventDefault();
    try {
      if (store.id) await api(`/api/stores/${store.id}`, { method: "PUT", body: f });
      else await api("/api/stores", { method: "POST", body: f });
      onSaved();
    } catch (e2) { setErr(e2.message); }
  }
  return (
    <Modal title={store.id ? "Edit store" : "Add store"} onClose={onClose}>
      <form className="stack" onSubmit={save}>
        <Field label="Store name"><input className="input" required value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="e.g. Gulberg Branch" /></Field>
        <Field label="City"><input className="input" value={f.city} onChange={(e) => setF({ ...f, city: e.target.value })} placeholder="Lahore" /></Field>
        <Field label="Address"><input className="input" value={f.address} onChange={(e) => setF({ ...f, address: e.target.value })} /></Field>
        {err && <div style={{ color: "var(--danger)" }}>{err}</div>}
        <button className="btn primary">Save</button>
      </form>
    </Modal>
  );
}
