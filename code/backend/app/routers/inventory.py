"""UC-06 Adjust Inventory, inventory view with health status, stock transfers."""
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select

from ..config import get_settings
from ..deps import Ctx, owner_only, tenant_user
from ..models import (
    Forecast, Inventory, InventoryAdjustment, Product, ProductVariant, Sale, SaleItem, StockTransfer, Store,
    TransferStatus, User,
)
from ..schemas import AdjustIn
from ..services.common import notify
from ..models import utcnow

router = APIRouter(prefix="/api/inventory", tags=["inventory"])
settings = get_settings()


def get_or_create_inventory(db, tenant_id: int, store_id: int, variant_id: int) -> Inventory:
    inv = db.scalar(select(Inventory).where(Inventory.store_id == store_id, Inventory.variant_id == variant_id))
    if inv is None:
        inv = Inventory(tenant_id=tenant_id, store_id=store_id, variant_id=variant_id, quantity=0)
        db.add(inv)
        db.flush()
    return inv


def stock_status(qty: int, weekly_demand: float, weeks_idle: float | None) -> str:
    if qty <= 0:
        return "Out of stock"
    if weekly_demand > 0 and qty < weekly_demand * 2:
        return "Low stock"
    if (weekly_demand > 0 and qty / weekly_demand > settings.markdown_woc_threshold) or \
            (weekly_demand == 0 and (weeks_idle is None or weeks_idle >= 8)):
        return "Slow-moving"
    return "Healthy"


def inventory_rows(ctx: Ctx, store_id: int | None = None) -> list[dict]:
    db, tid = ctx.db, ctx.tenant_id
    store_q = select(Store).where(Store.tenant_id == tid, Store.is_active)
    allowed = ctx.allowed_store_ids()
    if allowed is not None:
        store_q = store_q.where(Store.id.in_(allowed))
    if store_id:
        store_q = store_q.where(Store.id == store_id)
    stores = db.scalars(store_q.order_by(Store.name)).all()
    sids = [s.id for s in stores]
    variants = db.execute(
        select(ProductVariant, Product).join(Product, Product.id == ProductVariant.product_id)
        .where(ProductVariant.tenant_id == tid, ProductVariant.is_active, Product.is_active)
        .order_by(Product.name, ProductVariant.size)).all()
    qty = {(r.store_id, r.variant_id): r for r in db.scalars(
        select(Inventory).where(Inventory.tenant_id == tid, Inventory.store_id.in_(sids)))}
    since = utcnow() - timedelta(weeks=8)
    recent = {(s, v): float(q) for s, v, q in db.execute(
        select(Sale.store_id, SaleItem.variant_id, func.sum(SaleItem.quantity))
        .join(SaleItem, SaleItem.sale_id == Sale.id)
        .where(Sale.tenant_id == tid, Sale.sale_date >= since, SaleItem.quantity > 0)
        .group_by(Sale.store_id, SaleItem.variant_id))}
    last = {(s, v): d for s, v, d in db.execute(
        select(Sale.store_id, SaleItem.variant_id, func.max(Sale.sale_date))
        .join(SaleItem, SaleItem.sale_id == Sale.id)
        .where(Sale.tenant_id == tid, SaleItem.quantity > 0).group_by(Sale.store_id, SaleItem.variant_id))}
    fc = {(s, v): float(q) for s, v, q in db.execute(
        select(Forecast.store_id, Forecast.variant_id, func.sum(Forecast.predicted_quantity))
        .where(Forecast.tenant_id == tid).group_by(Forecast.store_id, Forecast.variant_id))}
    H = settings.forecast_horizon_weeks
    out = []
    now = utcnow()
    for s in stores:
        for v, p in variants:
            k = (s.id, v.id)
            inv = qty.get(k)
            q = inv.quantity if inv else 0
            if inv is None and k not in recent and k not in last:
                continue  # variant never stocked or sold in this store
            weekly = fc[k] / H if k in fc else recent.get(k, 0.0) / 8
            idle = (now - last[k]).days / 7 if k in last else None
            out.append({
                "store_id": s.id, "store_name": s.name, "variant_id": v.id, "product_id": p.id,
                "product_name": p.name, "category": p.category, "sku": v.sku, "size": v.size, "color": v.color,
                "price": float(v.current_price), "quantity": q, "weekly_demand": round(weekly, 2),
                "weeks_of_cover": round(q / weekly, 1) if weekly > 0 else None,
                "status": stock_status(q, weekly, idle),
                "updated_at": inv.updated_at if inv else None,
            })
    return out


@router.get("")
def list_inventory(store_id: int | None = None, status: str = "", search: str = "", page: int = 1,
                   page_size: int = 25, ctx: Ctx = Depends(tenant_user)):
    if store_id:
        ctx.check_store(store_id)
    rows = inventory_rows(ctx, store_id)
    summary = {}
    for r in rows:
        summary[r["status"]] = summary.get(r["status"], 0) + 1
    if status:
        rows = [r for r in rows if r["status"] == status]
    if search:
        s = search.lower()
        rows = [r for r in rows if s in r["product_name"].lower() or s in r["sku"].lower()]
    page, page_size = max(page, 1), min(max(page_size, 1), 200)
    return {"total": len(rows), "page": page, "page_size": page_size, "summary": summary,
            "rows": rows[(page - 1) * page_size: page * page_size]}


@router.get("/stock/{variant_id}")
def stock_across_branches(variant_id: int, ctx: Ctx = Depends(tenant_user)):
    """Current stock of a variant across all branches (shown in POS)."""
    v = ctx.db.get(ProductVariant, variant_id)
    if not v or v.tenant_id != ctx.tenant_id:
        raise HTTPException(404, "Variant not found")
    stores = ctx.db.scalars(select(Store).where(Store.tenant_id == ctx.tenant_id, Store.is_active)
                            .order_by(Store.name)).all()
    qty = dict(ctx.db.execute(select(Inventory.store_id, Inventory.quantity)
                              .where(Inventory.variant_id == variant_id)).all())
    return [{"store_id": s.id, "store_name": s.name, "quantity": qty.get(s.id, 0)} for s in stores]


@router.post("/adjust")
def adjust(body: AdjustIn, ctx: Ctx = Depends(tenant_user)):
    """UC-06: set a new on-hand quantity with a reason; negative quantities rejected; every change logged."""
    if body.new_quantity < 0:
        raise HTTPException(422, "Quantity cannot be negative")
    ctx.check_store(body.store_id)
    v = ctx.db.get(ProductVariant, body.variant_id)
    if not v or v.tenant_id != ctx.tenant_id:
        raise HTTPException(404, "Variant not found")
    inv = get_or_create_inventory(ctx.db, ctx.tenant_id, body.store_id, body.variant_id)
    old = inv.quantity
    inv.quantity = body.new_quantity
    inv.updated_at = utcnow()
    ctx.db.add(InventoryAdjustment(tenant_id=ctx.tenant_id, store_id=body.store_id, variant_id=body.variant_id,
                                   old_quantity=old, new_quantity=body.new_quantity, reason=body.reason.strip(),
                                   user_id=ctx.user.id))
    ctx.db.commit()
    return {"store_id": body.store_id, "variant_id": body.variant_id, "old_quantity": old,
            "new_quantity": inv.quantity}


@router.get("/adjustments")
def adjustments(store_id: int | None = None, page: int = 1, page_size: int = 25, ctx: Ctx = Depends(tenant_user)):
    q = (select(InventoryAdjustment, Store.name, ProductVariant.sku, Product.name, User.name)
         .join(Store, Store.id == InventoryAdjustment.store_id)
         .join(ProductVariant, ProductVariant.id == InventoryAdjustment.variant_id)
         .join(Product, Product.id == ProductVariant.product_id)
         .join(User, User.id == InventoryAdjustment.user_id)
         .where(InventoryAdjustment.tenant_id == ctx.tenant_id))
    allowed = ctx.allowed_store_ids()
    if allowed is not None:
        q = q.where(InventoryAdjustment.store_id.in_(allowed))
    if store_id:
        q = q.where(InventoryAdjustment.store_id == store_id)
    q = q.order_by(InventoryAdjustment.created_at.desc())
    total = ctx.db.scalar(select(func.count()).select_from(q.subquery()))
    rows = ctx.db.execute(q.limit(page_size).offset((max(page, 1) - 1) * page_size)).all()
    return {"total": total, "page": page, "page_size": page_size, "rows": [{
        "id": a.id, "store_name": sn, "sku": sku, "product_name": pn, "old_quantity": a.old_quantity,
        "new_quantity": a.new_quantity, "change": a.new_quantity - a.old_quantity, "reason": a.reason,
        "user_name": un, "created_at": a.created_at} for a, sn, sku, pn, un in rows]}


# ------------------------------------------------------------------ transfers
@router.get("/transfers")
def list_transfers(ctx: Ctx = Depends(tenant_user)):
    S = {s.id: s.name for s in ctx.db.scalars(select(Store).where(Store.tenant_id == ctx.tenant_id))}
    q = (select(StockTransfer, ProductVariant.sku, Product.name)
         .join(ProductVariant, ProductVariant.id == StockTransfer.variant_id)
         .join(Product, Product.id == ProductVariant.product_id)
         .where(StockTransfer.tenant_id == ctx.tenant_id).order_by(StockTransfer.created_at.desc()).limit(200))
    allowed = ctx.allowed_store_ids()
    out = []
    for t, sku, pn in ctx.db.execute(q).all():
        if allowed is not None and t.from_store_id not in allowed and t.to_store_id not in allowed:
            continue
        out.append({"id": t.id, "from_store": S.get(t.from_store_id), "to_store": S.get(t.to_store_id),
                    "from_store_id": t.from_store_id, "to_store_id": t.to_store_id, "sku": sku,
                    "product_name": pn, "quantity": t.quantity, "status": t.status.value,
                    "created_at": t.created_at, "completed_at": t.completed_at})
    return out


@router.post("/transfers/{transfer_id}/complete")
def complete_transfer(transfer_id: int, ctx: Ctx = Depends(tenant_user)):
    """Pending -> Completed: decrement source and increment destination in one transaction."""
    t = ctx.db.get(StockTransfer, transfer_id)
    if not t or t.tenant_id != ctx.tenant_id:
        raise HTTPException(404, "Transfer not found")
    allowed = ctx.allowed_store_ids()
    if allowed is not None and t.to_store_id not in allowed:
        raise HTTPException(403, "Only the receiving store's manager or the owner can confirm receipt")
    if t.status != TransferStatus.pending:
        raise HTTPException(400, f"Transfer is already {t.status.value}")
    src = get_or_create_inventory(ctx.db, ctx.tenant_id, t.from_store_id, t.variant_id)
    if src.quantity < t.quantity:
        raise HTTPException(409, f"Source store now has only {src.quantity} units; cannot complete transfer")
    dst = get_or_create_inventory(ctx.db, ctx.tenant_id, t.to_store_id, t.variant_id)
    src.quantity -= t.quantity
    dst.quantity += t.quantity
    now = utcnow()
    src.updated_at = dst.updated_at = now
    t.status = TransferStatus.completed
    t.completed_at = now
    notify(ctx.db, ctx.tenant_id, f"Transfer #{t.id} of {t.quantity} units completed.")
    ctx.db.commit()
    return {"id": t.id, "status": t.status.value}


@router.post("/transfers/{transfer_id}/cancel")
def cancel_transfer(transfer_id: int, ctx: Ctx = Depends(owner_only)):
    t = ctx.db.get(StockTransfer, transfer_id)
    if not t or t.tenant_id != ctx.tenant_id:
        raise HTTPException(404, "Transfer not found")
    if t.status != TransferStatus.pending:
        raise HTTPException(400, "Only pending transfers can be cancelled")
    t.status = TransferStatus.cancelled
    ctx.db.commit()
    return {"id": t.id, "status": t.status.value}
