from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..deps import Ctx, owner_only, tenant_user
from ..models import Inventory, Sale, Store, User
from ..schemas import StoreIn

router = APIRouter(prefix="/api/stores", tags=["stores"])


def store_out(s: Store, **extra) -> dict:
    return {"id": s.id, "name": s.name, "city": s.city, "address": s.address, "is_active": s.is_active, **extra}


@router.get("")
def list_stores(include_archived: bool = False, ctx: Ctx = Depends(tenant_user)):
    q = select(Store).where(Store.tenant_id == ctx.tenant_id)
    if not include_archived:
        q = q.where(Store.is_active)
    allowed = ctx.allowed_store_ids()
    if allowed is not None:
        q = q.where(Store.id.in_(allowed))
    stores = ctx.db.scalars(q.order_by(Store.name)).all()
    stock = dict(ctx.db.execute(
        select(Inventory.store_id, func.coalesce(func.sum(Inventory.quantity), 0))
        .where(Inventory.tenant_id == ctx.tenant_id).group_by(Inventory.store_id)).all())
    managers = dict(ctx.db.execute(
        select(User.store_id, func.count()).where(User.tenant_id == ctx.tenant_id, User.store_id.is_not(None))
        .group_by(User.store_id)).all())
    return [store_out(s, units_in_stock=int(stock.get(s.id, 0)), managers=managers.get(s.id, 0)) for s in stores]


@router.post("", status_code=201)
def create_store(body: StoreIn, ctx: Ctx = Depends(owner_only)):
    exists = ctx.db.scalar(select(Store).where(Store.tenant_id == ctx.tenant_id,
                                               func.lower(Store.name) == body.name.strip().lower()))
    if exists:
        raise HTTPException(409, "A store with this name already exists")
    s = Store(tenant_id=ctx.tenant_id, name=body.name.strip(), city=body.city.strip(), address=body.address.strip())
    ctx.db.add(s)
    ctx.db.commit()
    return store_out(s)


@router.put("/{store_id}")
def update_store(store_id: int, body: StoreIn, ctx: Ctx = Depends(owner_only)):
    s = ctx.check_store(store_id)
    s.name, s.city, s.address = body.name.strip(), body.city.strip(), body.address.strip()
    ctx.db.commit()
    return store_out(s)


@router.delete("/{store_id}")
def delete_store(store_id: int, ctx: Ctx = Depends(owner_only)):
    """UC-03: a store with sales history is archived instead of deleted."""
    s = ctx.check_store(store_id)
    has_sales = ctx.db.scalar(select(func.count()).select_from(Sale).where(Sale.store_id == s.id))
    if has_sales:
        s.is_active = False
        ctx.db.commit()
        return {"archived": True, "message": "Store has sales history, so it was archived instead of deleted."}
    try:
        ctx.db.query(Inventory).filter(Inventory.store_id == s.id).delete()
        ctx.db.query(User).filter(User.store_id == s.id).update({User.store_id: None})
        ctx.db.delete(s)
        ctx.db.commit()
        return {"deleted": True}
    except IntegrityError:  # referenced by adjustments / transfers -> keep history, archive instead
        ctx.db.rollback()
        s = ctx.check_store(store_id)
        s.is_active = False
        ctx.db.commit()
        return {"archived": True, "message": "Store has stock history, so it was archived instead of deleted."}


@router.post("/{store_id}/restore")
def restore_store(store_id: int, ctx: Ctx = Depends(owner_only)):
    s = ctx.check_store(store_id)
    s.is_active = True
    ctx.db.commit()
    return store_out(s)
