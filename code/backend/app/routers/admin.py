"""UC-15 Manage Tenants (system administrator). The admin never sees sales data."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select

from ..deps import Ctx, admin_only, current_plan
from ..models import Role, Store, Tenant, TenantStatus, User

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/tenants")
def tenants(search: str = "", ctx: Ctx = Depends(admin_only)):
    q = select(Tenant).order_by(Tenant.created_at.desc())
    if search:
        q = q.where(func.lower(Tenant.business_name).like(f"%{search.lower()}%"))
    out = []
    for t in ctx.db.scalars(q):
        owner = ctx.db.scalar(select(User).where(User.tenant_id == t.id, User.role == Role.owner))
        out.append({
            "id": t.id, "business_name": t.business_name, "status": t.status.value, "created_at": t.created_at,
            "plan": current_plan(ctx.db, t.id).value, "owner_email": owner.email if owner else None,
            "owner_name": owner.name if owner else None,
            "stores": ctx.db.scalar(select(func.count()).select_from(Store).where(Store.tenant_id == t.id)),
            "users": ctx.db.scalar(select(func.count()).select_from(User).where(User.tenant_id == t.id)),
        })
    return out


@router.get("/stats")
def stats(ctx: Ctx = Depends(admin_only)):
    total = ctx.db.scalar(select(func.count()).select_from(Tenant))
    suspended = ctx.db.scalar(select(func.count()).select_from(Tenant).where(Tenant.status == TenantStatus.suspended))
    paid = sum(1 for t in ctx.db.scalars(select(Tenant.id)) if current_plan(ctx.db, t).value == "paid")
    return {"tenants": total, "suspended": suspended, "paid": paid, "free": total - paid}


def _set(ctx: Ctx, tenant_id: int, status: TenantStatus):
    t = ctx.db.get(Tenant, tenant_id)
    if not t:
        raise HTTPException(404, "Tenant not found")
    t.status = status
    ctx.db.commit()
    return {"id": t.id, "status": t.status.value}


@router.post("/tenants/{tenant_id}/suspend")
def suspend(tenant_id: int, ctx: Ctx = Depends(admin_only)):
    return _set(ctx, tenant_id, TenantStatus.suspended)


@router.post("/tenants/{tenant_id}/reactivate")
def reactivate(tenant_id: int, ctx: Ctx = Depends(admin_only)):
    return _set(ctx, tenant_id, TenantStatus.active)
