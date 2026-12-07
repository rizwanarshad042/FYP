from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import Ctx, current_plan, get_ctx
from ..models import Plan, Role, Store, Subscription, Tenant, TenantStatus, User
from ..schemas import LoginIn, RegisterIn
from ..security import create_token, hash_password, verify_password
from ..services.common import notify

router = APIRouter(prefix="/api/auth", tags=["auth"])


def user_out(db: Session, user: User) -> dict:
    out = {"id": user.id, "name": user.name, "email": user.email, "role": user.role.value,
           "tenant_id": user.tenant_id, "store_id": user.store_id}
    if user.tenant_id:
        t = db.get(Tenant, user.tenant_id)
        out["business_name"] = t.business_name
        out["plan"] = current_plan(db, t.id).value
        if user.store_id:
            s = db.get(Store, user.store_id)
            out["store_name"] = s.name if s else None
    return out


@router.post("/register", status_code=201)
def register(body: RegisterIn, db: Session = Depends(get_db)):
    """UC-01: tenant + Free subscription + owner account in ONE transaction."""
    email = body.email.lower()
    if db.scalar(select(User).where(func.lower(User.email) == email)):
        raise HTTPException(409, "An account with this email already exists")
    try:
        tenant = Tenant(business_name=body.business_name.strip())
        db.add(tenant)
        db.flush()
        db.add(Subscription(tenant_id=tenant.id, plan=Plan.free))
        user = User(tenant_id=tenant.id, name=body.name.strip(), email=email,
                    password_hash=hash_password(body.password), role=Role.owner)
        db.add(user)
        db.flush()
        notify(db, tenant.id, f"Welcome to StockSense, {user.name}! Start by adding your stores and products.", user.id)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"token": create_token(user.id, tenant.id, user.role.value), "user": user_out(db, user)}


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    """UC-02"""
    user = db.scalar(select(User).where(func.lower(User.email) == body.email.lower()))
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Invalid email or password")
    if not user.is_active:
        raise HTTPException(403, "Your account has been deactivated")
    if user.role != Role.admin:
        tenant = db.get(Tenant, user.tenant_id)
        if tenant.status == TenantStatus.suspended:
            raise HTTPException(403, "This business account is suspended. Contact the administrator.")
    return {"token": create_token(user.id, user.tenant_id, user.role.value), "user": user_out(db, user)}


@router.get("/me")
def me(ctx: Ctx = Depends(get_ctx)):
    return user_out(ctx.db, ctx.user)
