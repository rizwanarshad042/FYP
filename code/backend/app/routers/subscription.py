"""UC-14 Manage Subscription (simulated payment gateway)."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from ..config import get_settings
from ..deps import Ctx, owner_only
from ..models import Payment, Plan, Subscription
from ..schemas import PaymentIn
from ..services.common import notify

router = APIRouter(prefix="/api/subscription", tags=["subscription"])
settings = get_settings()

DECLINE_CARDS = {"4000000000000002", "4000000000009995"}  # test cards that simulate a declined payment

PLANS = [
    {"plan": "free", "name": "Free", "price": 0,
     "features": ["Unlimited stores and products", "Point of Sale", "Inventory adjustments with audit log",
                  "CSV / Excel sales upload", "Dashboard"]},
    {"plan": "paid", "name": "Growth", "price": settings.paid_plan_price,
     "features": ["Everything in Free", "Weekly / monthly demand forecasts (LightGBM)",
                  "Stock redistribution between branches", "Markdown (discount) recommendations",
                  "Reorder recommendations", "Explanations and estimated Rs impact"]},
]


def luhn_ok(num: str) -> bool:
    digits = [int(c) for c in num if c.isdigit()]
    if len(digits) < 12:
        return False
    checksum = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2:
            d *= 2
            if d > 9:
                d -= 9
        checksum += d
    return checksum % 10 == 0


def _current(ctx: Ctx) -> Subscription | None:
    return ctx.db.scalar(select(Subscription).where(Subscription.tenant_id == ctx.tenant_id,
                                                    Subscription.end_date.is_(None)).order_by(Subscription.id.desc()))


def _switch(ctx: Ctx, plan: Plan):
    cur = _current(ctx)
    if cur:
        cur.end_date = date.today()
    ctx.db.add(Subscription(tenant_id=ctx.tenant_id, plan=plan, start_date=date.today()))


@router.get("")
def get_subscription(ctx: Ctx = Depends(owner_only)):
    cur = _current(ctx)
    history = ctx.db.scalars(select(Subscription).where(Subscription.tenant_id == ctx.tenant_id)
                             .order_by(Subscription.id.desc())).all()
    payments = ctx.db.scalars(select(Payment).where(Payment.tenant_id == ctx.tenant_id)
                              .order_by(Payment.id.desc()).limit(10)).all()
    return {
        "plan": cur.plan.value if cur else "free", "since": cur.start_date if cur else None, "plans": PLANS,
        "history": [{"plan": s.plan.value, "start_date": s.start_date, "end_date": s.end_date} for s in history],
        "payments": [{"id": p.id, "amount": float(p.amount), "card_last4": p.card_last4, "success": p.success,
                      "message": p.message, "created_at": p.created_at} for p in payments],
    }


@router.post("/upgrade")
def upgrade(body: PaymentIn, ctx: Ctx = Depends(owner_only)):
    if ctx.plan() == Plan.paid:
        raise HTTPException(400, "You are already on the paid plan")
    num = "".join(c for c in body.card_number if c.isdigit())
    ok, msg = True, "Payment approved"
    mm, yy = int(body.expiry[:2]), int(body.expiry[3:])
    today = date.today()
    if not luhn_ok(num):
        ok, msg = False, "Invalid card number"
    elif not 1 <= mm <= 12 or (2000 + yy, mm) < (today.year, today.month):
        ok, msg = False, "Card expired"
    elif num in DECLINE_CARDS:
        ok, msg = False, "Payment declined by bank"
    ctx.db.add(Payment(tenant_id=ctx.tenant_id, amount=settings.paid_plan_price, card_last4=num[-4:],
                       success=ok, message=msg))
    if not ok:
        ctx.db.commit()  # failed payment is recorded; plan stays the same
        raise HTTPException(402, f"{msg}. Your plan was not changed.")
    _switch(ctx, Plan.paid)
    notify(ctx.db, ctx.tenant_id, "Upgraded to the paid plan. Run a forecast to get recommendations.", ctx.user.id)
    ctx.db.commit()
    return {"plan": "paid", "message": "Upgrade successful"}


@router.post("/downgrade")
def downgrade(ctx: Ctx = Depends(owner_only)):
    """Downgrade keeps all data; paid features are simply hidden."""
    if ctx.plan() == Plan.free:
        raise HTTPException(400, "You are already on the free plan")
    _switch(ctx, Plan.free)
    notify(ctx.db, ctx.tenant_id, "Downgraded to the free plan. Your data has been kept.", ctx.user.id)
    ctx.db.commit()
    return {"plan": "free", "message": "Downgraded. All your data is kept."}
