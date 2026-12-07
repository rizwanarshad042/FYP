"""Request dependencies: authentication, role checks, tenant scoping, plan gating."""
from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import get_db
from .models import Plan, Role, Store, Subscription, Tenant, TenantStatus, User
from .security import decode_token

bearer = HTTPBearer(auto_error=False)


@dataclass
class Ctx:
    user: User
    tenant: Tenant | None
    db: Session

    @property
    def tenant_id(self) -> int:
        return self.tenant.id  # type: ignore[union-attr]

    @property
    def is_owner(self) -> bool:
        return self.user.role == Role.owner

    @property
    def is_manager(self) -> bool:
        return self.user.role == Role.manager

    def allowed_store_ids(self) -> list[int] | None:
        """None = all stores of the tenant (owner); manager is limited to one store."""
        if self.is_manager:
            return [self.user.store_id] if self.user.store_id else []
        return None

    def check_store(self, store_id: int) -> Store:
        store = self.db.get(Store, store_id)
        if not store or store.tenant_id != self.tenant_id:
            raise HTTPException(404, "Store not found")
        allowed = self.allowed_store_ids()
        if allowed is not None and store_id not in allowed:
            raise HTTPException(403, "You can only access your assigned store")
        return store

    def plan(self) -> Plan:
        return current_plan(self.db, self.tenant_id)


def current_plan(db: Session, tenant_id: int) -> Plan:
    sub = db.scalar(
        select(Subscription)
        .where(Subscription.tenant_id == tenant_id, Subscription.end_date.is_(None))
        .order_by(Subscription.id.desc())
    )
    return sub.plan if sub else Plan.free


def get_ctx(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> Ctx:
    if not creds:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    try:
        payload = decode_token(creds.credentials)
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    user = db.get(User, int(payload["sub"]))
    if not user or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account disabled")
    tenant = None
    if user.role != Role.admin:
        tenant = db.get(Tenant, user.tenant_id)
        if not tenant or tenant.status != TenantStatus.active:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Your business account is suspended")
        if payload.get("tid") != tenant.id:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token tenant mismatch")
    return Ctx(user=user, tenant=tenant, db=db)


def tenant_user(ctx: Ctx = Depends(get_ctx)) -> Ctx:
    if ctx.user.role == Role.admin:
        raise HTTPException(403, "Administrators cannot access business data")
    return ctx


def owner_only(ctx: Ctx = Depends(tenant_user)) -> Ctx:
    if not ctx.is_owner:
        raise HTTPException(403, "Only the business owner can do this")
    return ctx


def paid_only(ctx: Ctx = Depends(tenant_user)) -> Ctx:
    if ctx.plan() != Plan.paid:
        raise HTTPException(402, "This feature requires the paid plan. Upgrade from the Subscription page.")
    return ctx


def admin_only(ctx: Ctx = Depends(get_ctx)) -> Ctx:
    if ctx.user.role != Role.admin:
        raise HTTPException(403, "Administrator only")
    return ctx
