"use client";

import { useState } from "react";
import { api, fmtDate } from "@/lib/api";
import { Alert, Badge, Empty, ErrorBox, Field, Loading, Modal, PageHead, useData, useToast } from "@/components/ui";

export default function Team() {
  const toast = useToast();
  const users = useData(() => api("/api/users"));
  const stores = useData(() => api("/api/stores"));
  const [invite, setInvite] = useState(false);
  const [invited, setInvited] = useState(null);

  async function update(u, body, msg) {
    try {
      await api(`/api/users/${u.id}`, { method: "PATCH", body });
      toast(msg);
      users.reload();
    } catch (e) { toast(e.message, "error"); }
  }

  return (
    <>
      <PageHead title="Store managers" subtitle="Managers can sell and manage stock only at their assigned store.">
        <button className="btn primary" onClick={() => setInvite(true)} disabled={!stores.data?.length}>+ Invite manager</button>
      </PageHead>
      {invited && (
        <div style={{ marginBottom: 16 }}>
          <Alert level="success">
            <div style={{ flex: 1 }}>
              <b>{invited.invite_message}</b><br />
              Temporary password for {invited.email}: <span className="kbd">{invited.temporary_password}</span> (shown once - share it securely).
            </div>
            <button className="btn sm" onClick={() => setInvited(null)}>Done</button>
          </Alert>
        </div>
      )}
      {users.error && <ErrorBox error={users.error} />}
      <div className="card">
        {users.loading && !users.data ? <Loading /> : users.data?.length <= 1 ? (
          <Empty icon="👥" title="No managers yet">Invite a manager by email and assign them to a store.</Empty>
        ) : (
          <table className="table">
            <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Assigned store</th><th>Status</th><th>Added</th><th></th></tr></thead>
            <tbody>
              {users.data.map((u) => (
                <tr key={u.id}>
                  <td style={{ fontWeight: 600 }}>{u.name}</td>
                  <td>{u.email}</td>
                  <td><Badge tone={u.role === "owner" ? "primary" : ""}>{u.role === "owner" ? "Owner" : "Manager"}</Badge></td>
                  <td>
                    {u.role === "manager" ? (
                      <select className="input" style={{ height: 32, width: 190 }} value={u.store_id || ""}
                        onChange={(e) => update(u, { store_id: Number(e.target.value) }, "Store reassigned")}>
                        {stores.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                      </select>
                    ) : "All stores"}
                  </td>
                  <td><Badge tone={u.is_active ? "ok" : ""}>{u.is_active ? "Active" : "Disabled"}</Badge></td>
                  <td>{fmtDate(u.created_at)}</td>
                  <td className="right">
                    {u.role === "manager" && (
                      <button className={`btn sm ${u.is_active ? "danger" : ""}`} onClick={() => update(u, { is_active: !u.is_active }, u.is_active ? "Manager disabled" : "Manager enabled")}>
                        {u.is_active ? "Disable" : "Enable"}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      {invite && <InviteModal stores={stores.data} onClose={() => setInvite(false)}
        onDone={(r) => { setInvite(false); setInvited(r); users.reload(); }} />}
    </>
  );
}

function InviteModal({ stores, onClose, onDone }) {
  const [f, setF] = useState({ name: "", email: "", store_id: stores[0]?.id || "" });
  const [err, setErr] = useState("");
  async function save(e) {
    e.preventDefault();
    try {
      onDone(await api("/api/users/managers", { method: "POST", body: { ...f, store_id: Number(f.store_id) } }));
    } catch (e2) { setErr(e2.message); }
  }
  return (
    <Modal title="Invite store manager" onClose={onClose}>
      <form className="stack" onSubmit={save}>
        <Field label="Full name"><input className="input" required value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
        <Field label="Email"><input className="input" type="email" required value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
        <Field label="Assign to store">
          <select className="input" value={f.store_id} onChange={(e) => setF({ ...f, store_id: e.target.value })}>
            {stores.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        </Field>
        {err && <div style={{ color: "var(--danger)" }}>{err}</div>}
        <button className="btn primary">Send invitation</button>
      </form>
    </Modal>
  );
}
