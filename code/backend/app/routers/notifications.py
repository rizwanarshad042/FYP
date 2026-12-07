from fastapi import APIRouter, Depends
from sqlalchemy import or_, select, update

from ..deps import Ctx, tenant_user
from ..models import Notification

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


def _mine(ctx: Ctx):
    return (Notification.tenant_id == ctx.tenant_id) & or_(Notification.user_id == ctx.user.id,
                                                            Notification.user_id.is_(None))


@router.get("")
def list_notifications(ctx: Ctx = Depends(tenant_user)):
    rows = ctx.db.scalars(select(Notification).where(_mine(ctx)).order_by(Notification.id.desc()).limit(50)).all()
    return [{"id": n.id, "message": n.message, "is_read": n.is_read, "created_at": n.created_at} for n in rows]


@router.post("/read-all")
def read_all(ctx: Ctx = Depends(tenant_user)):
    ctx.db.execute(update(Notification).where(_mine(ctx)).values(is_read=True))
    ctx.db.commit()
    return {"ok": True}


@router.post("/{nid}/read")
def read_one(nid: int, ctx: Ctx = Depends(tenant_user)):
    ctx.db.execute(update(Notification).where(_mine(ctx), Notification.id == nid).values(is_read=True))
    ctx.db.commit()
    return {"ok": True}
