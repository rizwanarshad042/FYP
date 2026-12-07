"use client";

import { useState } from "react";
import { api, rs } from "@/lib/api";
import { useAuth } from "@/components/AuthProvider";
import { Empty, ErrorBox, Field, Loading, Modal, PageHead, Pager, useData, useToast } from "@/components/ui";

export default function Products() {
  const { user } = useAuth();
  const owner = user.role === "owner";
  const toast = useToast();
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [page, setPage] = useState(1);
  const [edit, setEdit] = useState(null); // product or {} for new
  const [addVariant, setAddVariant] = useState(null);
  const q = new URLSearchParams({ page, page_size: 20, ...(search && { search }), ...(category && { category }) });
  const { data, error, loading, reload } = useData(() => api(`/api/products?${q}`), [search, category, page]);

  async function remove(p) {
    if (!confirm(`Remove ${p.name}? Products with sales history are archived instead.`)) return;
    try {
      const r = await api(`/api/products/${p.id}`, { method: "DELETE" });
      toast(r.archived ? "Product archived (it has sales history)" : "Product deleted");
      reload();
    } catch (e) { toast(e.message, "error"); }
  }

  return (
    <>
      <PageHead title="Products" subtitle="Products and their size / colour variants. SKUs are unique across your business.">
        {owner && <button className="btn primary" onClick={() => setEdit({})}>+ Add product</button>}
      </PageHead>
      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <div className="row">
          <input className="input" style={{ width: 280 }} placeholder="Search name or SKU" value={search} onChange={(e) => { setSearch(e.target.value); setPage(1); }} />
          <select className="input" style={{ width: 200 }} value={category} onChange={(e) => { setCategory(e.target.value); setPage(1); }}>
            <option value="">All categories</option>
            {data?.categories?.map((c) => <option key={c}>{c}</option>)}
          </select>
        </div>
      </div>
      {error && <ErrorBox error={error} />}
      <div className="card">
        {loading && !data ? <Loading /> : data.rows.length === 0 ? (
          <Empty icon="👟" title="No products yet">{owner && "Add your first product with its sizes."}</Empty>
        ) : (
          <>
            <table className="table">
              <thead><tr><th>Product</th><th>Category</th><th className="right">Cost</th><th className="right">Price</th><th>Sizes / variants (stock)</th>{owner && <th></th>}</tr></thead>
              <tbody>
                {data.rows.map((p) => (
                  <tr key={p.id}>
                    <td style={{ fontWeight: 600 }}>{p.name}</td>
                    <td>{p.category}</td>
                    <td className="right num">{rs(p.cost_price)}</td>
                    <td className="right num">{rs(p.selling_price)}</td>
                    <td>
                      <div className="row" style={{ gap: 6 }}>
                        {p.variants.map((v) => (
                          <span key={v.id} className="badge" title={`${v.sku} · ${rs(v.current_price)}`}>
                            {v.size || v.sku}{v.color ? ` ${v.color}` : ""} · {v.stock}
                            {v.current_price !== p.selling_price && <span style={{ color: "var(--info)" }}> · {rs(v.current_price)}</span>}
                          </span>
                        ))}
                        {owner && <button className="btn ghost sm" onClick={() => setAddVariant(p)}>+ size</button>}
                      </div>
                    </td>
                    {owner && (
                      <td className="right nowrap">
                        <button className="btn sm" onClick={() => setEdit(p)}>Edit</button>{" "}
                        <button className="btn sm danger" onClick={() => remove(p)}>Remove</button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
            <Pager page={data.page} pageSize={data.page_size} total={data.total} onPage={setPage} />
          </>
        )}
      </div>
      {edit && <ProductModal product={edit} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); reload(); toast("Product saved"); }} />}
      {addVariant && <VariantModal product={addVariant} onClose={() => setAddVariant(null)} onSaved={() => { setAddVariant(null); reload(); toast("Variant added"); }} />}
    </>
  );
}

function ProductModal({ product, onClose, onSaved }) {
  const isNew = !product.id;
  const [f, setF] = useState({
    name: product.name || "", category: product.category || "Footwear",
    cost_price: product.cost_price ?? "", selling_price: product.selling_price ?? "",
  });
  const [variants, setVariants] = useState(isNew ? [{ size: "", color: "", sku: "" }] : []);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  function quickSizes(sizes) {
    const prefix = (f.name.match(/\b\w/g) || ["P"]).join("").toUpperCase().slice(0, 3);
    setVariants(sizes.map((s) => ({ size: s, color: "", sku: `${prefix}-${s}` })));
  }

  async function save(e) {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      const body = { ...f, cost_price: Number(f.cost_price), selling_price: Number(f.selling_price) };
      if (isNew) await api("/api/products", { method: "POST", body: { ...body, variants: variants.filter((v) => v.sku.trim()) } });
      else await api(`/api/products/${product.id}`, { method: "PUT", body });
      onSaved();
    } catch (e2) { setErr(e2.message); } finally { setBusy(false); }
  }

  return (
    <Modal wide title={isNew ? "Add product" : `Edit ${product.name}`} onClose={onClose}>
      <form className="stack" onSubmit={save}>
        <div className="form-grid">
          <Field label="Product name"><input className="input" required value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
          <Field label="Category"><input className="input" value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })} /></Field>
          <Field label="Cost price (Rs)"><input className="input" type="number" min="0" step="0.01" required value={f.cost_price} onChange={(e) => setF({ ...f, cost_price: e.target.value })} /></Field>
          <Field label="Selling price (Rs)"><input className="input" type="number" min="1" step="0.01" required value={f.selling_price} onChange={(e) => setF({ ...f, selling_price: e.target.value })} /></Field>
        </div>
        {isNew && (
          <div>
            <div className="row between" style={{ marginBottom: 8 }}>
              <h3>Sizes / variants</h3>
              <div className="row" style={{ gap: 6 }}>
                <span className="small muted">Quick fill:</span>
                <button type="button" className="btn sm" onClick={() => quickSizes(["40", "41", "42", "43", "44"])}>Shoes 40-44</button>
                <button type="button" className="btn sm" onClick={() => quickSizes(["S", "M", "L", "XL"])}>S-XL</button>
              </div>
            </div>
            <table className="table">
              <thead><tr><th>Size</th><th>Colour</th><th>SKU</th><th></th></tr></thead>
              <tbody>
                {variants.map((v, i) => (
                  <tr key={i}>
                    {["size", "color", "sku"].map((k) => (
                      <td key={k}><input className="input" value={v[k]} onChange={(e) => setVariants(variants.map((x, j) => (j === i ? { ...x, [k]: e.target.value } : x)))} /></td>
                    ))}
                    <td><button type="button" className="btn ghost sm" onClick={() => setVariants(variants.filter((_, j) => j !== i))}>✕</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
            <button type="button" className="btn sm" style={{ marginTop: 8 }} onClick={() => setVariants([...variants, { size: "", color: "", sku: "" }])}>+ Add row</button>
          </div>
        )}
        {err && <div style={{ color: "var(--danger)" }}>{err}</div>}
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" disabled={busy}>Save product</button>
        </div>
      </form>
    </Modal>
  );
}

function VariantModal({ product, onClose, onSaved }) {
  const [f, setF] = useState({ size: "", color: "", sku: "", current_price: product.selling_price });
  const [err, setErr] = useState("");
  async function save(e) {
    e.preventDefault();
    try {
      await api(`/api/products/${product.id}/variants`, { method: "POST", body: { ...f, current_price: Number(f.current_price) } });
      onSaved();
    } catch (e2) { setErr(e2.message); }
  }
  return (
    <Modal title={`Add size to ${product.name}`} onClose={onClose}>
      <form className="stack" onSubmit={save}>
        <div className="form-grid">
          <Field label="Size"><input className="input" value={f.size} onChange={(e) => setF({ ...f, size: e.target.value })} /></Field>
          <Field label="Colour"><input className="input" value={f.color} onChange={(e) => setF({ ...f, color: e.target.value })} /></Field>
          <Field label="SKU"><input className="input" required value={f.sku} onChange={(e) => setF({ ...f, sku: e.target.value })} /></Field>
          <Field label="Price (Rs)"><input className="input" type="number" value={f.current_price} onChange={(e) => setF({ ...f, current_price: e.target.value })} /></Field>
        </div>
        {err && <div style={{ color: "var(--danger)" }}>{err}</div>}
        <button className="btn primary">Add variant</button>
      </form>
    </Modal>
  );
}
