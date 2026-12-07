"""UC-09 View Dashboard and Alerts."""
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from ..deps import Ctx, tenant_user
from ..models import (
    Job, Notification, Plan, Product, ProductVariant, RecStatus, Recommendation, Sale, SaleItem, Store,
)
from ..services.common import money
from .inventory import inventory_rows
from ..models import utcnow

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("")
def dashboard(ctx: Ctx = Depends(tenant_user)):
    db, tid = ctx.db, ctx.tenant_id
    allowed = ctx.allowed_store_ids()

    def scope(q):
        return q.where(Sale.store_id.in_(allowed)) if allowed is not None else q

    now = utcnow()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    prev_start = (month_start - timedelta(days=1)).replace(day=1)
    prev_same_point = prev_start + (now - month_start)
    total_sales = db.scalar(scope(select(func.count()).select_from(Sale).where(Sale.tenant_id == tid)))
    this_month = db.scalar(scope(select(func.coalesce(func.sum(Sale.total_amount), 0)).where(
        Sale.tenant_id == tid, Sale.sale_date >= month_start)))
    last_month = db.scalar(scope(select(func.coalesce(func.sum(Sale.total_amount), 0)).where(
        Sale.tenant_id == tid, Sale.sale_date >= prev_start, Sale.sale_date < prev_same_point)))
    change = ((float(this_month) - float(last_month)) / float(last_month) * 100) if float(last_month) else None

    inv = inventory_rows(ctx)
    stockout = [r for r in inv if r["status"] in ("Out of stock", "Low stock") and r["weekly_demand"] > 0]
    dead = [r for r in inv if r["status"] == "Slow-moving"]
    health = {}
    for r in inv:
        h = health.setdefault(r["store_name"], {"store": r["store_name"], "Healthy": 0, "Low stock": 0,
                                                "Out of stock": 0, "Slow-moving": 0})
        h[r["status"]] += 1

    plan = ctx.plan()
    open_recs = None
    impact = None
    if plan == Plan.paid:
        rq = select(func.count(), func.coalesce(func.sum(Recommendation.estimated_impact), 0)).where(
            Recommendation.tenant_id == tid, Recommendation.status == RecStatus.pending)
        if allowed is not None:
            rq = rq.where(Recommendation.source_store_id.in_(allowed) |
                          Recommendation.target_store_id.in_(allowed))
        open_recs, impact = db.execute(rq).one()

    recent = db.execute(scope(
        select(Sale, Store.name).join(Store, Store.id == Sale.store_id).where(Sale.tenant_id == tid)
        .order_by(Sale.sale_date.desc(), Sale.id.desc()).limit(8))).all()

    # weekly sales trend (last 12 weeks)
    since = now - timedelta(weeks=12)
    rows = db.execute(scope(select(Sale.sale_date, Sale.total_amount).where(
        Sale.tenant_id == tid, Sale.sale_date >= since))).all()
    trend = {}
    for d, amt in rows:
        wk = (d - timedelta(days=d.weekday())).date().isoformat()
        trend[wk] = trend.get(wk, 0) + float(amt)
    top = db.execute(scope(
        select(Product.name, func.sum(SaleItem.quantity).label("units"),
               func.sum(SaleItem.quantity * SaleItem.unit_price).label("rev"))
        .join(Sale, Sale.id == SaleItem.sale_id)
        .join(ProductVariant, ProductVariant.id == SaleItem.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(Sale.tenant_id == tid, Sale.sale_date >= now - timedelta(days=30))
        .group_by(Product.name).order_by(func.sum(SaleItem.quantity).desc()).limit(5))).all()

    alerts = []
    if total_sales == 0:
        alerts.append({"level": "info", "text": "No sales data yet. Record sales in POS or upload historical "
                                                "sales to unlock insights."})
    if plan == Plan.free:
        alerts.append({"level": "upgrade", "text": "Upgrade to the paid plan to see demand forecasts and "
                                                   "redistribution, markdown and reorder recommendations."})
    out_n = sum(1 for r in inv if r["status"] == "Out of stock" and r["weekly_demand"] > 0)
    if out_n:
        alerts.append({"level": "danger", "text": f"{out_n} item(s) with active demand are out of stock."})
    last_job = db.scalar(select(Job).where(Job.tenant_id == tid, Job.kind == "forecast")
                         .order_by(Job.id.desc()))
    if last_job and last_job.status.value == "failed":
        alerts.append({"level": "warning", "text": f"Last forecast run failed: {last_job.message[:160]}"})
    unread = db.scalar(select(func.count()).select_from(Notification).where(
        Notification.tenant_id == tid, Notification.is_read.is_(False),
        (Notification.user_id == ctx.user.id) | Notification.user_id.is_(None)))

    return {
        "plan": plan.value, "has_data": total_sales > 0,
        "kpis": {"sales_this_month": money(this_month), "sales_change_pct": round(change, 1) if change is not None else None,
                 "stockout_risk": len(stockout), "dead_stock_risk": len(dead),
                 "open_recommendations": open_recs, "potential_impact": money(impact) if impact is not None else None},
        "recent_sales": [{"id": s.id, "store_name": n, "sale_date": s.sale_date, "source": s.source.value,
                          "total_amount": money(s.total_amount)} for s, n in recent],
        "inventory_health": list(health.values()),
        "sales_trend": [{"week": k, "sales": round(v, 2)} for k, v in sorted(trend.items())],
        "top_products": [{"name": n, "units": int(u or 0), "revenue": money(r)} for n, u, r in top],
        "stockout_items": sorted(stockout, key=lambda r: -r["weekly_demand"])[:6],
        "dead_stock_items": sorted(dead, key=lambda r: -r["quantity"])[:6],
        "alerts": alerts, "unread_notifications": unread,
    }
