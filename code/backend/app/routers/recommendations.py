"""UC-11 Redistribution, UC-12 Markdown, UC-13 Reorder recommendations (paid plan)."""
import json
from datetime import datetime

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import func, select

from ..deps import Ctx, paid_only
from ..models import (
    Inventory, Product, ProductVariant, PurchaseOrder, RecStatus, RecType, Recommendation, StockTransfer, Store,
    TransferStatus, User,
)
from ..schemas import RecommendationAction
from ..services.common import money, notify
from ..models import utcnow

router = APIRouter(prefix="/api/recommendations", tags=["recommendations"])


def _owner(ctx: Ctx):
    if not ctx.is_owner:
        raise HTTPException(403, "Only the business owner can act on recommendations")


@router.get("")
def list_recs(type: str = "", status: str = "pending", page: int = 1, page_size: int = 20,
              ctx: Ctx = Depends(paid_only)):
    q = (select(Recommendation, ProductVariant.sku, ProductVariant.size, ProductVariant.current_price,
                Product.name, Product.cost_price)
         .join(ProductVariant, ProductVariant.id == Recommendation.variant_id)
         .join(Product, Product.id == ProductVariant.product_id)
         .where(Recommendation.tenant_id == ctx.tenant_id))
    if type:
        q = q.where(Recommendation.type == RecType(type))
    if status:
        q = q.where(Recommendation.status == RecStatus(status))
    allowed = ctx.allowed_store_ids()
    if allowed is not None:
        q = q.where(Recommendation.source_store_id.in_(allowed) | Recommendation.target_store_id.in_(allowed))
    total = ctx.db.scalar(select(func.count()).select_from(q.subquery()))
    counts = dict(ctx.db.execute(
        select(Recommendation.type, func.count()).where(Recommendation.tenant_id == ctx.tenant_id,
                                                        Recommendation.status == RecStatus.pending)
        .group_by(Recommendation.type)).all())
    page, page_size = max(page, 1), min(max(page_size, 1), 100)
    rows = ctx.db.execute(q.order_by(Recommendation.estimated_impact.desc())
                          .limit(page_size).offset((page - 1) * page_size)).all()
    stores = dict(ctx.db.execute(select(Store.id, Store.name).where(Store.tenant_id == ctx.tenant_id)).all())
    users = dict(ctx.db.execute(select(User.id, User.name).where(User.tenant_id == ctx.tenant_id)).all())
    return {
        "total": total, "page": page, "page_size": page_size,
        "counts": {t.value: counts.get(t, 0) for t in RecType},
        "rows": [{
            "id": r.id, "type": r.type.value, "status": r.status.value, "product_name": pn, "sku": sku,
            "size": size, "current_price": money(price), "cost_price": money(cost),
            "source_store_id": r.source_store_id, "source_store": stores.get(r.source_store_id),
            "target_store_id": r.target_store_id, "target_store": stores.get(r.target_store_id),
            "quantity": r.quantity, "suggested_discount": r.suggested_discount,
            "new_price": money(float(price) * (1 - r.suggested_discount)) if r.suggested_discount else None,
            "explanation": r.explanation, "drivers": json.loads(r.drivers or "[]"),
            "estimated_impact": money(r.estimated_impact), "created_at": r.created_at,
            "decided_at": r.decided_at, "decided_by": users.get(r.decided_by),
        } for r, sku, size, price, pn, cost in rows],
    }


def _get(ctx: Ctx, rec_id: int) -> Recommendation:
    r = ctx.db.get(Recommendation, rec_id)
    if not r or r.tenant_id != ctx.tenant_id:
        raise HTTPException(404, "Recommendation not found")
    if r.status != RecStatus.pending:
        raise HTTPException(400, f"Recommendation already {r.status.value}")
    return r


def _decide(ctx: Ctx, r: Recommendation, status: RecStatus):
    r.status = status
    r.decided_at = utcnow()
    r.decided_by = ctx.user.id


@router.post("/{rec_id}/accept")
def accept(rec_id: int, body: RecommendationAction = Body(default_factory=RecommendationAction),
           ctx: Ctx = Depends(paid_only)):
    _owner(ctx)
    r = _get(ctx, rec_id)
    db = ctx.db
    result: dict = {"id": r.id}
    if r.type == RecType.redistribution:
        qty = body.quantity or r.quantity
        # re-check the source store's stock at the moment of acceptance
        on_hand = db.scalar(select(Inventory.quantity).where(Inventory.store_id == r.source_store_id,
                                                             Inventory.variant_id == r.variant_id)) or 0
        committed = db.scalar(select(func.coalesce(func.sum(StockTransfer.quantity), 0)).where(
            StockTransfer.from_store_id == r.source_store_id, StockTransfer.variant_id == r.variant_id,
            StockTransfer.status == TransferStatus.pending)) or 0
        available = on_hand - committed
        if available < qty:
            raise HTTPException(409, f"Source store now has only {max(available, 0)} units available "
                                     f"(requested {qty}). Accept a smaller quantity or dismiss.")
        t = StockTransfer(tenant_id=ctx.tenant_id, from_store_id=r.source_store_id, to_store_id=r.target_store_id,
                          variant_id=r.variant_id, quantity=qty, status=TransferStatus.pending, recommendation_id=r.id)
        db.add(t)
        db.flush()
        result["transfer_id"] = t.id
        notify(db, ctx.tenant_id, f"Stock transfer #{t.id} created: {qty} units. Confirm receipt on the "
                                  f"Transfers page once the stock arrives.")
    elif r.type == RecType.markdown:
        v = db.get(ProductVariant, r.variant_id)
        old = float(v.current_price)
        v.current_price = round(old * (1 - r.suggested_discount), 2)
        result.update(old_price=old, new_price=float(v.current_price))
        notify(db, ctx.tenant_id, f"Markdown applied to {v.sku}: Rs {old:,.0f} -> Rs {float(v.current_price):,.0f}.")
    elif r.type == RecType.reorder:
        qty = body.quantity or r.quantity
        po = PurchaseOrder(tenant_id=ctx.tenant_id, store_id=r.source_store_id, variant_id=r.variant_id,
                           quantity=qty, recommendation_id=r.id)
        db.add(po)
        db.flush()
        result["purchase_order_id"] = po.id
    _decide(ctx, r, RecStatus.actioned)
    db.commit()
    result["status"] = r.status.value
    return result


@router.post("/{rec_id}/dismiss")
def dismiss(rec_id: int, ctx: Ctx = Depends(paid_only)):
    _owner(ctx)
    r = _get(ctx, rec_id)
    _decide(ctx, r, RecStatus.dismissed)
    ctx.db.commit()
    return {"id": r.id, "status": r.status.value}


@router.get("/purchase-orders")
def purchase_orders(ctx: Ctx = Depends(paid_only)):
    rows = ctx.db.execute(
        select(PurchaseOrder, Store.name, ProductVariant.sku, Product.name)
        .join(Store, Store.id == PurchaseOrder.store_id)
        .join(ProductVariant, ProductVariant.id == PurchaseOrder.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(PurchaseOrder.tenant_id == ctx.tenant_id).order_by(PurchaseOrder.created_at.desc()).limit(200)).all()
    return [{"id": po.id, "store_name": sn, "sku": sku, "product_name": pn, "quantity": po.quantity,
             "status": po.status, "created_at": po.created_at} for po, sn, sku, pn in rows]


@router.post("/purchase-orders/{po_id}/receive")
def receive_po(po_id: int, ctx: Ctx = Depends(paid_only)):
    _owner(ctx)
    po = ctx.db.get(PurchaseOrder, po_id)
    if not po or po.tenant_id != ctx.tenant_id:
        raise HTTPException(404, "Purchase order not found")
    if po.status != "open":
        raise HTTPException(400, "Purchase order already received")
    inv = ctx.db.scalar(select(Inventory).where(Inventory.store_id == po.store_id,
                                                Inventory.variant_id == po.variant_id))
    if inv is None:
        inv = Inventory(tenant_id=ctx.tenant_id, store_id=po.store_id, variant_id=po.variant_id, quantity=0)
        ctx.db.add(inv)
    inv.quantity += po.quantity
    inv.updated_at = utcnow()
    po.status = "received"
    ctx.db.commit()
    return {"id": po.id, "status": po.status}
