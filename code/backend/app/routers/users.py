"""UC-04 Manage Store Managers."""
import secrets
import string

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select

from ..deps import Ctx, owner_only
from ..models import Role, Store, User
from ..schemas import ManagerIn, ManagerUpdate
from ..security import hash_password
from ..services.common import notify

router = APIRouter(prefix="/api/users", tags=["users"])


def _out(u: User, stores: dict) -> dict:
    return {"id": u.id, "name": u.name, "email": u.email, "role": u.role.value, "is_active": u.is_active,
            "store_id": u.store_id, "store_name": stores.get(u.store_id), "created_at": u.created_at}


@router.get("")
def list_users(ctx: Ctx = Depends(owner_only)):
    stores = dict(ctx.db.execute(select(Store.id, Store.name).where(Store.tenant_id == ctx.tenant_id)).all())
    users = ctx.db.scalars(select(User).where(User.tenant_id == ctx.tenant_id).order_by(User.role, User.name)).all()
    return [_out(u, stores) for u in users]


@router.post("/managers", status_code=201)
def invite_manager(body: ManagerIn, ctx: Ctx = Depends(owner_only)):
    if ctx.db.scalar(select(User).where(func.lower(User.email) == body.email.lower())):
        raise HTTPException(409, "This email is already registered")
    store = ctx.check_store(body.store_id)
    if not store.is_active:
        raise HTTPException(400, "Cannot assign a manager to an archived store")
    temp_password = body.password or "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(10))
    u = User(tenant_id=ctx.tenant_id, name=body.name.strip(), email=body.email.lower(),
             password_hash=hash_password(temp_password), role=Role.manager, store_id=store.id)
    ctx.db.add(u)
    ctx.db.flush()
    notify(ctx.db, ctx.tenant_id, f"Invitation sent to {u.email} as manager of {store.name}.", ctx.user.id)
    ctx.db.commit()
    # The invitation email is simulated: the temporary password is shown once to the owner.
    return {**_out(u, {store.id: store.name}), "temporary_password": temp_password,
            "invite_message": f"Invitation email (simulated) sent to {u.email}."}


@router.patch("/{user_id}")
def update_user(user_id: int, body: ManagerUpdate, ctx: Ctx = Depends(owner_only)):
    u = ctx.db.get(User, user_id)
    if not u or u.tenant_id != ctx.tenant_id:
        raise HTTPException(404, "User not found")
    if u.role != Role.manager:
        raise HTTPException(400, "Only store managers can be edited here")
    if body.name is not None:
        u.name = body.name
    if body.store_id is not None:
        ctx.check_store(body.store_id)
        u.store_id = body.store_id
    if body.is_active is not None:
        u.is_active = body.is_active
    ctx.db.commit()
    stores = dict(ctx.db.execute(select(Store.id, Store.name).where(Store.tenant_id == ctx.tenant_id)).all())
    return _out(u, stores)


@router.delete("/{user_id}")
def remove_user(user_id: int, ctx: Ctx = Depends(owner_only)):
    u = ctx.db.get(User, user_id)
    if not u or u.tenant_id != ctx.tenant_id or u.role != Role.manager:
        raise HTTPException(404, "Manager not found")
    u.is_active = False  # keep for audit trail of sales/adjustments
    ctx.db.commit()
    return {"deactivated": True}
