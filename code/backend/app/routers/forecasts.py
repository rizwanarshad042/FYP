"""UC-10 View Demand Forecast (paid plan)."""
import json
from collections import defaultdict
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select

from ..deps import Ctx, paid_only
from ..models import Forecast, Inventory, Job, JobStatus, Product, ProductVariant, Sale, SaleItem, Store
from ..services.common import start_job
from ..services.jobs import forecast_job, job_dict, run_in_thread
from ..models import utcnow

router = APIRouter(prefix="/api/forecasts", tags=["forecasts"])


@router.post("/run")
def run(ctx: Ctx = Depends(paid_only)):
    if not ctx.is_owner:
        raise HTTPException(403, "Only the owner can start a forecast run")
    running = ctx.db.scalar(select(Job).where(Job.tenant_id == ctx.tenant_id, Job.kind == "forecast",
                                              Job.status.in_([JobStatus.queued, JobStatus.running])))
    if running and (utcnow() - running.created_at) < timedelta(minutes=30):
        return job_dict(running)
    job = start_job(ctx.db, ctx.tenant_id, "forecast")
    run_in_thread(forecast_job, ctx.tenant_id, job.id)
    return job_dict(job)


@router.get("/jobs/latest")
def latest_job(ctx: Ctx = Depends(paid_only)):
    job = ctx.db.scalar(select(Job).where(Job.tenant_id == ctx.tenant_id, Job.kind == "forecast")
                        .order_by(Job.id.desc()))
    return job_dict(job) if job else None


@router.get("/jobs/{job_id}")
def get_job(job_id: int, ctx: Ctx = Depends(paid_only)):
    job = ctx.db.get(Job, job_id)
    if not job or job.tenant_id != ctx.tenant_id:
        raise HTTPException(404, "Job not found")
    return job_dict(job)


@router.get("")
def list_forecasts(store_id: int | None = None, search: str = "", horizon: str = "weekly", page: int = 1,
                   page_size: int = 25, ctx: Ctx = Depends(paid_only)):
    q = (select(Forecast, ProductVariant.sku, ProductVariant.size, Product.name, Store.name)
         .join(ProductVariant, ProductVariant.id == Forecast.variant_id)
         .join(Product, Product.id == ProductVariant.product_id)
         .join(Store, Store.id == Forecast.store_id)
         .where(Forecast.tenant_id == ctx.tenant_id))
    allowed = ctx.allowed_store_ids()
    if allowed is not None:
        q = q.where(Forecast.store_id.in_(allowed))
    if store_id:
        q = q.where(Forecast.store_id == store_id)
    rows = ctx.db.execute(q.order_by(Forecast.store_id, Forecast.variant_id, Forecast.step)).all()
    if not rows:
        has_sales = ctx.db.scalar(select(func.count()).select_from(Sale).where(Sale.tenant_id == ctx.tenant_id))
        return {"total": 0, "rows": [], "page": 1, "page_size": page_size,
                "message": "No forecasts yet. Click 'Run forecast' to generate them." if has_sales else
                "Not enough data: record sales in POS or upload historical sales first."}
    stock = {(i.store_id, i.variant_id): i.quantity for i in ctx.db.scalars(
        select(Inventory).where(Inventory.tenant_id == ctx.tenant_id))}
    series = {}
    for f, sku, size, pname, sname in rows:
        k = (f.store_id, f.variant_id)
        s = series.setdefault(k, {
            "store_id": f.store_id, "variant_id": f.variant_id, "store_name": sname, "product_name": pname,
            "sku": sku, "size": size, "model": f.model_name, "provisional": f.is_provisional,
            "demand_class": f.demand_class, "steps": [], "total": 0.0, "total_q90": 0.0,
            "stock": stock.get(k, 0), "generated_at": f.generated_at})
        s["steps"].append({"period_start": f.period_start, "predicted": round(f.predicted_quantity, 2),
                           "q90": round(f.q90_quantity, 2)})
        s["total"] += f.predicted_quantity
        s["total_q90"] += f.q90_quantity
    out = list(series.values())
    if search:
        t = search.lower()
        out = [s for s in out if t in s["product_name"].lower() or t in s["sku"].lower()]
    for s in out:
        s["total"] = round(s["total"], 1)
        s["total_q90"] = round(s["total_q90"], 1)
        s["cover_gap"] = round(s["stock"] - s["total_q90"], 1)
        if horizon == "monthly":
            s["steps"] = [{"period_start": s["steps"][0]["period_start"], "predicted": s["total"],
                           "q90": s["total_q90"]}]
    out.sort(key=lambda s: -s["total"])
    page, page_size = max(page, 1), min(max(page_size, 1), 200)
    return {"total": len(out), "page": page, "page_size": page_size,
            "rows": out[(page - 1) * page_size: page * page_size]}


@router.get("/series")
def series_detail(store_id: int, variant_id: int, weeks: int = 26, ctx: Ctx = Depends(paid_only)):
    ctx.check_store(store_id)
    v = ctx.db.get(ProductVariant, variant_id)
    if not v or v.tenant_id != ctx.tenant_id:
        raise HTTPException(404, "Variant not found")
    since = utcnow() - timedelta(weeks=weeks)
    hist = defaultdict(float)
    for d, q in ctx.db.execute(
        select(Sale.sale_date, SaleItem.quantity).join(SaleItem, SaleItem.sale_id == Sale.id)
        .where(Sale.tenant_id == ctx.tenant_id, Sale.store_id == store_id, SaleItem.variant_id == variant_id,
               Sale.sale_date >= since, SaleItem.quantity > 0)):
        hist[(d - timedelta(days=d.weekday())).date().isoformat()] += q
    fc = ctx.db.scalars(select(Forecast).where(Forecast.tenant_id == ctx.tenant_id, Forecast.store_id == store_id,
                                               Forecast.variant_id == variant_id).order_by(Forecast.step)).all()
    p = ctx.db.get(Product, v.product_id)
    return {
        "product_name": p.name, "sku": v.sku, "size": v.size,
        "history": [{"week": k, "actual": hist[k]} for k in sorted(hist)],
        "forecast": [{"week": f.period_start.isoformat(), "predicted": round(f.predicted_quantity, 2),
                      "q90": round(f.q90_quantity, 2)} for f in fc],
        "model": fc[0].model_name if fc else None, "provisional": fc[0].is_provisional if fc else None,
        "demand_class": fc[0].demand_class if fc else None,
        "drivers": json.loads(fc[0].drivers) if fc else [],
        "message": None if fc else "Not enough history to forecast this item at this branch yet.",
    }
