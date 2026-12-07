"""UC-07 Record Sale (POS): sale + items + inventory decrement in ONE transaction."""
import time
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import func, select

from ..deps import Ctx, tenant_user
from ..models import Inventory, Product, ProductVariant, Sale, SaleItem, SaleSource, Store, User
from ..schemas import SaleIn
from ..services.common import money
from ..models import utcnow

router = APIRouter(prefix="/api/sales", tags=["pos"])


@router.post("", status_code=201)
def record_sale(body: SaleIn, ctx: Ctx = Depends(tenant_user)):
    t0 = time.perf_counter()
    db = ctx.db
    store = ctx.check_store(body.store_id)
    if not store.is_active:
        raise HTTPException(400, "Store is archived")
    vids = [i.variant_id for i in body.items]
    variants = {v.id: v for v in db.scalars(select(ProductVariant).where(
        ProductVariant.id.in_(vids), ProductVariant.tenant_id == ctx.tenant_id))}
    missing = [vid for vid in vids if vid not in variants]
    if missing:
        raise HTTPException(404, f"Unknown product variant(s): {missing}")

    inv_q = select(Inventory).where(Inventory.store_id == store.id, Inventory.variant_id.in_(vids))
    if db.bind.dialect.name == "postgresql":
        inv_q = inv_q.with_for_update()  # row lock: concurrent sales cannot oversell silently
    inv = {i.variant_id: i for i in db.scalars(inv_q)}

    need: dict[int, int] = {}
    for it in body.items:
        need[it.variant_id] = need.get(it.variant_id, 0) + it.quantity
    short = [{"variant_id": vid, "sku": variants[vid].sku, "requested": q,
              "available": inv[vid].quantity if vid in inv else 0}
             for vid, q in need.items() if (inv[vid].quantity if vid in inv else 0) < q]
    if short and not body.allow_insufficient:
        db.rollback()
        return JSONResponse(status_code=409, content={
            "detail": "Insufficient stock for some items. Confirm to record the sale anyway.",
            "insufficient": short})
    try:
        sale = Sale(tenant_id=ctx.tenant_id, store_id=store.id, sale_date=utcnow(),
                    source=SaleSource.pos, user_id=ctx.user.id)
        total = 0.0
        for it in body.items:
            v = variants[it.variant_id]
            price = it.unit_price or float(v.current_price)
            total += price * it.quantity
            sale.items.append(SaleItem(tenant_id=ctx.tenant_id, variant_id=v.id, quantity=it.quantity,
                                       unit_price=price))
        sale.total_amount = round(total, 2)
        db.add(sale)
        for vid, q in need.items():
            row = inv.get(vid)
            if row is None:
                row = Inventory(tenant_id=ctx.tenant_id, store_id=store.id, variant_id=vid, quantity=0)
                db.add(row)
            row.quantity = max(0, row.quantity - q)  # stock record cannot go below zero
            row.updated_at = utcnow()
        db.commit()
    except Exception:
        db.rollback()
        raise
    elapsed = (time.perf_counter() - t0) * 1000
    return {"id": sale.id, "total_amount": money(sale.total_amount), "items": len(body.items),
            "warning": "Recorded with insufficient stock" if short else None, "elapsed_ms": round(elapsed, 1)}


@router.get("")
def list_sales(store_id: int | None = None, source: str = "", page: int = 1, page_size: int = 20,
               ctx: Ctx = Depends(tenant_user)):
    q = (select(Sale, Store.name, User.name).join(Store, Store.id == Sale.store_id)
         .outerjoin(User, User.id == Sale.user_id).where(Sale.tenant_id == ctx.tenant_id))
    allowed = ctx.allowed_store_ids()
    if allowed is not None:
        q = q.where(Sale.store_id.in_(allowed))
    if store_id:
        q = q.where(Sale.store_id == store_id)
    if source in ("POS", "Upload"):
        q = q.where(Sale.source == SaleSource(source))
    total = ctx.db.scalar(select(func.count()).select_from(q.subquery()))
    page, page_size = max(page, 1), min(max(page_size, 1), 200)
    rows = ctx.db.execute(q.order_by(Sale.sale_date.desc(), Sale.id.desc())
                          .limit(page_size).offset((page - 1) * page_size)).all()
    ids = [s.id for s, _, _ in rows]
    units = dict(ctx.db.execute(select(SaleItem.sale_id, func.sum(SaleItem.quantity))
                                .where(SaleItem.sale_id.in_(ids)).group_by(SaleItem.sale_id)).all())
    return {"total": total, "page": page, "page_size": page_size, "rows": [{
        "id": s.id, "store_name": sn, "sale_date": s.sale_date, "source": s.source.value,
        "total_amount": money(s.total_amount), "units": int(units.get(s.id, 0)), "user_name": un}
        for s, sn, un in rows]}


@router.get("/{sale_id}")
def get_sale(sale_id: int, ctx: Ctx = Depends(tenant_user)):
    s = ctx.db.get(Sale, sale_id)
    if not s or s.tenant_id != ctx.tenant_id:
        raise HTTPException(404, "Sale not found")
    ctx.check_store(s.store_id)
    items = ctx.db.execute(
        select(SaleItem, ProductVariant.sku, ProductVariant.size, Product.name)
        .join(ProductVariant, ProductVariant.id == SaleItem.variant_id)
        .join(Product, Product.id == ProductVariant.product_id).where(SaleItem.sale_id == s.id)).all()
    return {"id": s.id, "store_id": s.store_id, "sale_date": s.sale_date, "source": s.source.value,
            "total_amount": money(s.total_amount),
            "items": [{"sku": sku, "size": size, "product_name": pn, "quantity": i.quantity,
                       "unit_price": money(i.unit_price), "line_total": money(i.quantity * float(i.unit_price))}
                      for i, sku, size, pn in items]}
