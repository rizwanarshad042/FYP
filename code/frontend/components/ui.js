"use client";

import { createContext, useCallback, useContext, useEffect, useState } from "react";

export function Spinner() {
  return <span className="spinner" aria-label="Loading" />;
}

export function Loading({ text = "Loading..." }) {
  return (
    <div className="empty">
      <Spinner />
      <div style={{ marginTop: 8 }}>{text}</div>
    </div>
  );
}

export function Empty({ icon = "📭", title, children }) {
  return (
    <div className="empty">
      <div className="big">{icon}</div>
      <div style={{ fontWeight: 650, color: "var(--ink)" }}>{title}</div>
      {children && <div style={{ marginTop: 6 }}>{children}</div>}
    </div>
  );
}

export function PageHead({ title, subtitle, children }) {
  return (
    <div className="page-head">
      <div>
        <h1>{title}</h1>
        {subtitle && <p className="muted">{subtitle}</p>}
      </div>
      {children && <div className="row">{children}</div>}
    </div>
  );
}

export function Stat({ label, value, sub, tone = "accent" }) {
  return (
    <div className={`card stat ${tone}`}>
      <div className="label">{label}</div>
      <div className="value num">{value}</div>
      {sub && <div className="sub muted">{sub}</div>}
    </div>
  );
}

const STATUS_TONE = {
  Healthy: "ok", "Out of stock": "danger", "Low stock": "warn", "Slow-moving": "info",
  pending: "warn", completed: "ok", actioned: "ok", dismissed: "", cancelled: "", failed: "danger",
  awaiting_mapping: "info", awaiting_approval: "warn", processing: "info", importing: "info", running: "info",
  queued: "info", active: "ok", suspended: "danger", open: "warn", received: "ok", paid: "primary", free: "",
  smooth: "ok", erratic: "warn", intermittent: "info", lumpy: "danger",
};

export function Badge({ children, tone }) {
  const t = tone ?? STATUS_TONE[children] ?? "";
  return <span className={`badge ${t}`}>{typeof children === "string" ? children.replaceAll("_", " ") : children}</span>;
}

export function Modal({ title, onClose, children, footer, wide }) {
  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onClose?.();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="modal-back" onMouseDown={(e) => e.target === e.currentTarget && onClose?.()}>
      <div className={`modal ${wide ? "wide" : ""}`} role="dialog" aria-modal="true">
        <div className="modal-head">
          <h2>{title}</h2>
          <button className="btn ghost sm" onClick={onClose} aria-label="Close">✕</button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-foot">{footer}</div>}
      </div>
    </div>
  );
}

export function Pager({ page, pageSize, total, onPage }) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  if (total <= pageSize) return null;
  return (
    <div className="pager">
      <span>
        {(page - 1) * pageSize + 1}-{Math.min(page * pageSize, total)} of {total}
      </span>
      <div className="row">
        <button className="btn sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</button>
        <span>Page {page} / {pages}</span>
        <button className="btn sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</button>
      </div>
    </div>
  );
}

export function Field({ label, hint, children }) {
  return (
    <div className="field">
      {label && <label>{label}</label>}
      {children}
      {hint && <span className="hint">{hint}</span>}
    </div>
  );
}

export function Alert({ level = "info", children }) {
  return <div className={`alert ${level}`}>{children}</div>;
}

/* ---------- toasts ---------- */
const ToastCtx = createContext(() => {});

export function ToastProvider({ children }) {
  const [items, setItems] = useState([]);
  const push = useCallback((text, type = "ok") => {
    const id = Math.random();
    setItems((xs) => [...xs, { id, text, type }]);
    setTimeout(() => setItems((xs) => xs.filter((x) => x.id !== id)), 4500);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="toast-wrap">
        {items.map((t) => (
          <div key={t.id} className={`toast ${t.type === "error" ? "error" : ""}`}>{t.text}</div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

export function useToast() {
  return useContext(ToastCtx);
}

/* ---------- data hook ---------- */
export function useData(loader, deps = []) {
  const [state, setState] = useState({ data: null, error: null, loading: true });
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let alive = true;
    setState((s) => ({ ...s, loading: true }));
    loader()
      .then((data) => alive && setState({ data, error: null, loading: false }))
      .catch((error) => alive && setState({ data: null, error, loading: false }));
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { ...state, reload };
}

export function ErrorBox({ error }) {
  if (!error) return null;
  if (error.status === 402) {
    return (
      <div className="card card-pad">
        <Empty icon="🔒" title="This is a paid-plan feature">
          Forecasts and recommendations are available on the Growth plan.{" "}
          <a href="/subscription">Upgrade your plan</a>
        </Empty>
      </div>
    );
  }
  return <Alert level="danger">{error.message}</Alert>;
}
