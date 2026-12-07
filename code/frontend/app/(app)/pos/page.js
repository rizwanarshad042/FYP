"use client";

import { useEffect, useMemo, useState } from "react";
import { api, rs } from "@/lib/api";
import { useAuth } from "@/components/AuthProvider";
import { Alert, Badge, Empty, Field, Loading, Modal, PageHead, useData, useToast } from "@/components/ui";

export default function POS() {
  const { user } = useAuth();
  const toast = useToast();
  const stores = useData(() => api("/api/stores"));
  const variants = useData(() => api("/api/products/variants"));
  const [storeId, setStoreId] = useState("");
  const [productId, setProductId] = useState("");
  const [variantId, setVariantId] = useState(null);
  const [qty, setQty] = useState(1);
  const [cart, setCart] = useState([]);
  const [stockAll, setStockAll] = useState(null);
  const [storeStock, setStoreStock] = useState({});
  const [warning, setWarning] = useState(null);
  const [busy, setBusy] = useState(false);
  const [last, setLast] = useState(null);

  useEffect(() => {
    if (stores.data?.length && !storeId) setStoreId(String(user.store_id || stores.data[0].id));
  }, [stores.data, storeId, user.store_id]);

  // stock of every variant in the selected store (for size buttons)
  useEffect(() => {
    if (!storeId) return;
    api(`/api/inventory?store_id=${storeId}&page_size=200`).then((r) => {
      setStoreStock(Object.fromEntries(r.rows.map((x) => [x.variant_id, x.quantity])));
    }).catch(() => {});
  }, [storeId, last]);

  useEffect(() => {
    if (!variantId) return setStockAll(null);
    api(`/api/inventory/stock/${variantId}`).then(setStockAll).catch(() => setStockAll(null));
  }, [variantId, last]);

  const products = useMemo(() => {
    const m = new Map();
    for (const v of variants.data || []) {
      if (!m.has(v.product_id)) m.set(v.product_id, { id: v.product_id, name: v.product_name, category: v.category, variants: [] });
      m.get(v.product_id).variants.push(v);
    }
    return [...m.values()];
  }, [variants.data]);
  const product = products.find((p) => String(p.id) === String(productId));
  const variant = product?.variants.find((v) => v.id === variantId);
  const inCart = (vid) => cart.filter((c) => c.variant.id === vid).reduce((s, c) => s + c.qty, 0);
  const total = cart.reduce((s, c) => s + c.qty * c.variant.current_price, 0);

  function addToCart() {
    if (!variant || qty < 1) return;
    setCart((c) => {
      const i = c.findIndex((x) => x.variant.id === variant.id);
      if (i >= 0) return c.map((x, j) => (j === i ? { ...x, qty: x.qty + qty } : x));
      return [...c, { variant, product, qty }];
    });
    setQty(1);
  }

  async function complete(allow = false) {
    setBusy(true);
    try {
      const res = await api("/api/sales", {
        method: "POST",
        body: { store_id: Number(storeId), allow_insufficient: allow, items: cart.map((c) => ({ variant_id: c.variant.id, quantity: c.qty })) },
      });
      setLast(res);
      setCart([]);
      setWarning(null);
      toast(`Sale #${res.id} saved · ${rs(res.total_amount)} · ${res.elapsed_ms} ms`);
    } catch (e) {
      if (e.status === 409 && e.data?.insufficient) setWarning(e.data.insufficient);
      else toast(e.message, "error");
    } finally {
      setBusy(false);
    }
  }

  if (stores.loading || variants.loading) return <Loading />;
  if (!stores.data?.length) return <Empty icon="🏬" title="No store yet">Add a store before recording sales.</Empty>;
  if (!products.length) return <Empty icon="👟" title="No products yet">Add products and sizes on the Products page.</Empty>;
  const storeName = stores.data.find((s) => String(s.id) === storeId)?.name;

  return (
    <>
      <PageHead title="Point of Sale" subtitle="Record a sale. Stock is updated instantly." />
      {last && (
        <div style={{ marginBottom: 16 }}>
          <Alert level="success">
            <span style={{ flex: 1 }}>Sale #{last.id} completed: <b>{rs(last.total_amount)}</b> ({last.items} item lines, saved in {last.elapsed_ms} ms){last.warning ? ` · ${last.warning}` : ""}</span>
            <button className="btn sm" onClick={() => setLast(null)}>Dismiss</button>
          </Alert>
        </div>
      )}
      <div className="pos-grid">
        <div className="card card-pad stack" style={{ gap: 18 }}>
          <div className="form-grid">
            <Field label="Store">
              <select className="input" value={storeId} disabled={user.role === "manager" || cart.length > 0}
                onChange={(e) => setStoreId(e.target.value)}>
                {stores.data.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select>
            </Field>
            <Field label="Product">
              <select className="input" value={productId} onChange={(e) => { setProductId(e.target.value); setVariantId(null); }}>
                <option value="">Select a product</option>
                {products.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </Field>
          </div>
          {product && (
            <Field label="Size" hint="Number under each size = pairs in stock at this store">
              <div className="size-grid">
                {product.variants.map((v) => {
                  const st = (storeStock[v.id] ?? 0) - inCart(v.id);
                  return (
                    <button key={v.id} className={`size-btn ${variantId === v.id ? "active" : ""}`} onClick={() => setVariantId(v.id)}
                      title={v.sku} style={{ height: 52, display: "flex", flexDirection: "column", justifyContent: "center", lineHeight: 1.1 }}>
                      <span>{v.size || v.sku}</span>
                      <span style={{ fontSize: 11, fontWeight: 500, opacity: 0.8 }}>{st} left</span>
                    </button>
                  );
                })}
              </div>
            </Field>
          )}
          {variant && (
            <div className="row" style={{ alignItems: "flex-end", gap: 16 }}>
              <Field label="Quantity">
                <div className="qty">
                  <button onClick={() => setQty((q) => Math.max(1, q - 1))}>−</button>
                  <input value={qty} onChange={(e) => setQty(Math.max(1, parseInt(e.target.value || "1", 10) || 1))} />
                  <button onClick={() => setQty((q) => q + 1)}>+</button>
                </div>
              </Field>
              <div>
                <div className="small muted">Unit price</div>
                <div style={{ fontSize: 20, fontWeight: 750 }}>{rs(variant.current_price)}</div>
              </div>
              <div style={{ flex: 1 }} />
              <button className="btn primary lg" onClick={addToCart}>Add to sale</button>
            </div>
          )}
          {variant && (storeStock[variant.id] ?? 0) - inCart(variant.id) < qty && (
            <Alert level="warning">Only {(storeStock[variant.id] ?? 0) - inCart(variant.id)} in stock at {storeName}. Check other branches on the right.</Alert>
          )}
          <div>
            <h3 style={{ marginBottom: 10 }}>Current stock across branches</h3>
            {!stockAll ? <p className="muted small">Select a product and size to see stock at every branch.</p> : (
              <table className="table">
                <thead><tr><th>Branch</th><th className="right">In stock</th><th></th></tr></thead>
                <tbody>
                  {stockAll.map((s) => (
                    <tr key={s.store_id}>
                      <td>{s.store_name}{String(s.store_id) === storeId && <span className="muted"> (this store)</span>}</td>
                      <td className="right num" style={{ fontWeight: 650 }}>{s.quantity}</td>
                      <td className="right"><Badge tone={s.quantity === 0 ? "danger" : s.quantity < 3 ? "warn" : "ok"}>
                        {s.quantity === 0 ? "Out" : s.quantity < 3 ? "Low" : "Available"}</Badge></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>

        <div className="card card-pad" style={{ position: "sticky", top: 80 }}>
          <div className="row between"><h2>Current sale</h2><span className="muted small">{storeName}</span></div>
          {cart.length === 0 ? <Empty icon="🛒" title="No items yet">Pick a product and size to add it.</Empty> : (
            <div style={{ marginTop: 8 }}>
              {cart.map((c, i) => (
                <div key={c.variant.id} className="cart-line">
                  <div>
                    <div style={{ fontWeight: 600 }}>{c.product.name}</div>
                    <div className="small muted">Size {c.variant.size} · {c.variant.sku} · {c.qty} × {rs(c.variant.current_price)}</div>
                  </div>
                  <div className="row" style={{ gap: 6 }}>
                    <span className="num" style={{ fontWeight: 650 }}>{rs(c.qty * c.variant.current_price)}</span>
                    <button className="btn ghost sm" onClick={() => setCart(cart.filter((_, j) => j !== i))} aria-label="Remove">✕</button>
                  </div>
                </div>
              ))}
              <div className="total-row"><span>Total</span><span className="num">{rs(total)}</span></div>
            </div>
          )}
          <button className="btn primary lg block" style={{ marginTop: 14 }} disabled={!cart.length || busy} onClick={() => complete(false)}>
            {busy ? "Saving..." : "Complete sale"}
          </button>
          {cart.length > 0 && <button className="btn ghost block" style={{ marginTop: 6 }} onClick={() => setCart([])}>Clear</button>}
        </div>
      </div>

      {warning && (
        <Modal title="Insufficient stock" onClose={() => setWarning(null)}
          footer={<>
            <button className="btn" onClick={() => setWarning(null)}>Go back</button>
            <button className="btn primary" disabled={busy} onClick={() => complete(true)}>Record sale anyway</button>
          </>}>
          <p style={{ marginBottom: 12 }}>The system shows less stock than this sale needs. If the items are physically here, the stock record may be out of date.</p>
          <table className="table">
            <thead><tr><th>SKU</th><th className="right">Requested</th><th className="right">In stock</th></tr></thead>
            <tbody>{warning.map((w) => <tr key={w.variant_id}><td>{w.sku}</td><td className="right">{w.requested}</td><td className="right">{w.available}</td></tr>)}</tbody>
          </table>
        </Modal>
      )}
    </>
  );
}
