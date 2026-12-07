"use client";

import { useEffect, useRef, useState } from "react";
import { api, download, fmtDate, fmtNum } from "@/lib/api";
import { Alert, Badge, Empty, Field, Loading, PageHead, Spinner, useData, useToast } from "@/components/ui";

const FIELD_LABELS = {
  date: "Date", store: "Store / branch", sku: "SKU", quantity: "Quantity", unit_price: "Unit price",
  product_name: "Product name", size: "Size", color: "Colour", category: "Category", receipt_id: "Receipt / invoice no.",
};

export default function UploadPage() {
  const toast = useToast();
  const recent = useData(() => api("/api/uploads"));
  const [job, setJob] = useState(null); // upload response incl. headers/preview
  const [mapping, setMapping] = useState({});
  const [dateFormat, setDateFormat] = useState("auto");
  const [drag, setDrag] = useState(false);
  const [busy, setBusy] = useState(false);
  const fileRef = useRef(null);

  // poll while a background step runs
  const reloadRecent = recent.reload;
  useEffect(() => {
    if (!job || !["processing", "importing"].includes(job.status)) return;
    const t = setInterval(async () => {
      const j = await api(`/api/uploads/${job.id}`).catch(() => null);
      if (j && j.status !== job.status) {
        setJob((prev) => ({ ...prev, ...j }));
        reloadRecent();
        if (j.status === "completed") toast(`Imported ${fmtNum(j.rows_accepted)} rows`);
        if (j.status === "failed") toast("Upload failed - nothing was imported", "error");
      }
    }, 1200);
    return () => clearInterval(t);
  }, [job, reloadRecent, toast]);

  async function onFile(file) {
    if (!file) return;
    setBusy(true);
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await api("/api/uploads", { method: "POST", form });
      setJob(res);
      setMapping(res.suggested_mapping);
      setDateFormat("auto");
      recent.reload();
    } catch (e) {
      toast(e.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function validate() {
    setBusy(true);
    try {
      const j = await api(`/api/uploads/${job.id}/validate`, { method: "POST", body: { column_mapping: mapping, date_format: dateFormat } });
      setJob((prev) => ({ ...prev, ...j }));
    } catch (e) {
      toast(e.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function act(action) {
    setBusy(true);
    try {
      const j = await api(`/api/uploads/${job.id}/${action}`, { method: "POST" });
      setJob((prev) => ({ ...prev, ...j }));
      recent.reload();
    } catch (e) {
      toast(e.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function openJob(id) {
    const j = await api(`/api/uploads/${id}`);
    setJob(j);
    setMapping(j.column_mapping);
  }

  return (
    <>
      <PageHead title="Upload sales report" subtitle="Import past sales from CSV or Excel so forecasts can learn from your history.">
        <button className="btn" onClick={() => download("/api/uploads/template", "stocksense_sales_template.csv")}>⬇ Download sample template</button>
      </PageHead>

      {!job && (
        <div className={`dropzone ${drag ? "drag" : ""}`} onClick={() => fileRef.current?.click()}
          onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
          onDrop={(e) => { e.preventDefault(); setDrag(false); onFile(e.dataTransfer.files[0]); }}>
          <input ref={fileRef} type="file" accept=".csv,.xlsx,.xlsm" hidden onChange={(e) => onFile(e.target.files[0])} />
          <div style={{ fontSize: 34 }}>{busy ? <Spinner /> : "📄"}</div>
          <h3 style={{ marginTop: 8 }}>Drag and drop your file here, or click to browse</h3>
          <p className="muted" style={{ marginTop: 6 }}>CSV or Excel (.xlsx), up to 100,000+ rows. Columns needed: date, store, SKU, quantity.</p>
        </div>
      )}

      {job && (
        <div className="card card-pad stack" style={{ gap: 18 }}>
          <div className="row between">
            <div>
              <h2>{job.file_name}</h2>
              <div className="small muted">Uploaded {fmtDate(job.uploaded_at, true)}</div>
            </div>
            <div className="row">
              <Badge>{job.status}</Badge>
              <button className="btn sm" onClick={() => setJob(null)}>Upload another file</button>
            </div>
          </div>
          <Steps status={job.status} />

          {job.status === "awaiting_mapping" && !job.headers && (
            <Alert level="info">This upload was not validated. Upload the file again to map its columns.</Alert>
          )}
          {(job.status === "awaiting_mapping" || job.status === "failed") && job.headers && (
            <>
              {job.status === "failed" && <Alert level="danger">{job.error}</Alert>}
              <div>
                <h3>1. Match your columns</h3>
                <p className="muted small" style={{ margin: "4px 0 12px" }}>We guessed the matches from your header names. Fields marked * are required.</p>
                <div className="grid g3">
                  {[...job.fields.required, ...job.fields.optional].map((f) => (
                    <Field key={f} label={`${FIELD_LABELS[f]}${job.fields.required.includes(f) ? " *" : ""}`}>
                      <select className="input" value={mapping[f] || ""} onChange={(e) => setMapping({ ...mapping, [f]: e.target.value })}>
                        <option value="">- not in file -</option>
                        {job.headers.map((h) => <option key={h} value={h}>{h}</option>)}
                      </select>
                    </Field>
                  ))}
                  <Field label="Date format" hint="Choose explicitly if days and months could be confused">
                    <select className="input" value={dateFormat} onChange={(e) => setDateFormat(e.target.value)}>
                      {job.date_formats.map((d) => <option key={d} value={d}>{d === "auto" ? "Detect automatically" : d}</option>)}
                    </select>
                  </Field>
                </div>
              </div>
              <div>
                <h3 style={{ marginBottom: 8 }}>Preview (first rows)</h3>
                <div className="table-wrap">
                  <table className="table">
                    <thead><tr>{job.headers.map((h) => <th key={h}>{h}</th>)}</tr></thead>
                    <tbody>{job.preview.map((r, i) => <tr key={i}>{job.headers.map((h) => <td key={h}>{String(r[h] ?? "")}</td>)}</tr>)}</tbody>
                  </table>
                </div>
              </div>
              <div className="row">
                <button className="btn primary" disabled={busy || !job.fields.required.every((f) => mapping[f])} onClick={validate}>Validate file</button>
                <button className="btn" onClick={() => act("cancel")}>Cancel</button>
              </div>
            </>
          )}

          {job.status === "processing" && <div className="row"><Spinner /> Checking every row... large files take a minute.</div>}
          {job.status === "importing" && <div className="row"><Spinner /> Importing into your sales history (single transaction)...</div>}
          {job.status === "failed" && !job.headers && <Alert level="danger">{job.error || "Upload failed"}</Alert>}

          {["awaiting_approval", "completed", "importing"].includes(job.status) && job.report && <Report job={job} />}

          {job.status === "awaiting_approval" && (
            <div className="row">
              <button className="btn primary" disabled={busy || job.rows_accepted === 0} onClick={() => act("approve")}>
                Approve and import {fmtNum(job.rows_accepted)} rows
              </button>
              <button className="btn" onClick={() => setJob({ ...job, status: "awaiting_mapping", headers: job.headers })} disabled={!job.headers}>Change mapping</button>
              <button className="btn danger" onClick={() => act("cancel")}>Cancel upload</button>
            </div>
          )}
          {job.status === "completed" && <Alert level="success">Imported. Forecasts will use this history on the next run.</Alert>}
        </div>
      )}

      <div className="card" style={{ marginTop: 20 }}>
        <div className="card-head"><h2>Recent uploads</h2></div>
        <div className="card-body">
          {recent.loading && !recent.data ? <Loading /> : !recent.data?.length ? <Empty title="No uploads yet" /> : (
            <table className="table">
              <thead><tr><th>File</th><th>Uploaded</th><th className="right">Rows</th><th className="right">Accepted</th><th className="right">Rejected</th><th className="right">Flagged</th><th>Status</th><th></th></tr></thead>
              <tbody>
                {recent.data.map((u) => (
                  <tr key={u.id}>
                    <td style={{ fontWeight: 600 }}>{u.file_name}</td>
                    <td>{fmtDate(u.uploaded_at, true)}</td>
                    <td className="right num">{fmtNum(u.rows_total)}</td>
                    <td className="right num">{fmtNum(u.rows_accepted)}</td>
                    <td className="right num">{fmtNum(u.rows_rejected)}</td>
                    <td className="right num">{fmtNum(u.rows_flagged)}</td>
                    <td><Badge>{u.status}</Badge></td>
                    <td className="right"><button className="btn sm" onClick={() => openJob(u.id)}>Open</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </>
  );
}

function Steps({ status }) {
  const steps = [["awaiting_mapping", "Map columns"], ["processing", "Validate"], ["awaiting_approval", "Review report"], ["importing", "Import"], ["completed", "Done"]];
  const idx = steps.findIndex(([s]) => s === status);
  return (
    <div className="row" style={{ gap: 6 }}>
      {steps.map(([s, label], i) => (
        <span key={s} className={`badge ${i < idx ? "ok" : i === idx ? "primary" : ""}`}>{i + 1}. {label}</span>
      ))}
    </div>
  );
}

function Report({ job }) {
  const r = job.report;
  return (
    <div className="stack">
      <h3>Upload report</h3>
      <div className="grid g4">
        <div className="card stat accent"><div className="label">Rows in file</div><div className="value">{fmtNum(job.rows_total)}</div></div>
        <div className="card stat accent"><div className="label">Accepted</div><div className="value" style={{ color: "var(--ok)" }}>{fmtNum(job.rows_accepted)}</div></div>
        <div className="card stat danger"><div className="label">Rejected</div><div className="value" style={{ color: "var(--danger)" }}>{fmtNum(job.rows_rejected)}</div></div>
        <div className="card stat warn"><div className="label">Flagged (kept)</div><div className="value">{fmtNum(job.rows_flagged)}</div>
          <div className="sub muted">{r.duplicates} possible duplicates · {r.outliers} unusual quantities</div></div>
      </div>
      <div className="row small muted">
        {r.date_range?.[0] && <span>Dates: {r.date_range[0]} to {r.date_range[1]}</span>}
        <span>· Returns (negative quantity): {r.returns}</span>
        {r.new_sku_count > 0 && <span>· New SKUs that will be created: {r.new_sku_count} ({r.new_skus.slice(0, 6).join(", ")}{r.new_sku_count > 6 ? "..." : ""})</span>}
      </div>
      {Object.keys(r.reasons || {}).length > 0 && (
        <div className="grid g2">
          <div>
            <h3 style={{ marginBottom: 8 }}>Why rows were rejected</h3>
            <table className="table">
              <tbody>{Object.entries(r.reasons).map(([k, v]) => <tr key={k}><td>{k}</td><td className="right num">{fmtNum(v)}</td></tr>)}</tbody>
            </table>
            <button className="btn sm" style={{ marginTop: 8 }} onClick={() => download(`/api/uploads/${job.id}/rejected`, `rejected_rows_${job.id}.csv`)}>⬇ Download rejected rows</button>
          </div>
          <div>
            <h3 style={{ marginBottom: 8 }}>Examples</h3>
            <div className="table-wrap" style={{ maxHeight: 260, overflow: "auto" }}>
              <table className="table">
                <thead><tr><th>Row</th><th>Date</th><th>Store</th><th>SKU</th><th>Qty</th><th>Reason</th></tr></thead>
                <tbody>{r.rejected_sample.slice(0, 50).map((x) => (
                  <tr key={x.row}><td>{x.row}</td><td>{x.date_raw}</td><td>{x.store_raw}</td><td>{x.sku}</td><td>{x.qty_raw}</td><td className="small">{x.reason}</td></tr>
                ))}</tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
