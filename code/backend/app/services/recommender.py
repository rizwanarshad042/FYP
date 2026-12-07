"""Recommendation engine (report Ch. 5.5-5.7).

For each variant and store:  N = I - (D + SS),  SS = max(0, Q0.9 - D)  (weekly spreads combined as sqrt of sum of squares)
  I includes incoming accepted (pending) transfers and excludes outgoing ones.
Order of decisions: 1) redistribution (transportation LP)  2) markdowns  3) reorders.
"""
import json
import math
from collections import defaultdict
from datetime import datetime

import numpy as np
from scipy.optimize import linprog
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import (
    Forecast, Inventory, Product, ProductVariant, RecStatus, RecType, Recommendation, Role, Sale, SaleItem,
    StockTransfer, Store, TransferStatus, User,
)
from . import markdown as md
from .common import notify
from ..models import utcnow

settings = get_settings()
MARKDOWN_WINDOW_WEEKS = 8


def solve_transport(supply: dict, demand: dict, margin: dict, cost) -> dict:
    """max sum (m_j - c_ij) x_ij  s.t. sum_j x_ij <= s_i, sum_i x_ij <= d_j, x >= 0.

    Only arcs with m_j - c_ij > 0 are allowed. Returns {(i, j): units}.
    """
    arcs = [(i, j) for i in supply for j in demand if i != j and margin[j] - cost(i, j) > 0]
    if not arcs:
        return {}
    c = np.array([-(margin[j] - cost(i, j)) for i, j in arcs])
    S, D = list(supply), list(demand)
    A, b = [], []
    for i in S:
        A.append([1.0 if a[0] == i else 0.0 for a in arcs])
        b.append(supply[i])
    for j in D:
        A.append([1.0 if a[1] == j else 0.0 for a in arcs])
        b.append(demand[j])
    res = linprog(c, A_ub=np.array(A), b_ub=np.array(b), bounds=[(0, None)] * len(arcs), method="highs")
    if not res.success:
        return {}
    out = {}
    for (i, j), x in zip(arcs, res.x):
        units = int(math.floor(x + 1e-6))
        if units > 0:
            out[(i, j)] = units
    return out


def _fmt(v: float) -> str:
    return f"Rs {v:,.0f}"


def _drivers_text(drivers: list) -> str:
    if not drivers:
        return ""
    parts = [f"{d['label']} ({'raises' if d['effect'] == 'up' else 'lowers'} demand)" for d in drivers[:3]]
    return " Main forecast drivers: " + "; ".join(parts) + "."


def generate(db: Session, tenant_id: int, job_id: int | None = None) -> dict:
    H = settings.forecast_horizon_weeks
    stores = {s.id: s for s in db.scalars(select(Store).where(Store.tenant_id == tenant_id, Store.is_active))}
    variants = {v.id: v for v in db.scalars(select(ProductVariant).where(ProductVariant.tenant_id == tenant_id))}
    products = {p.id: p for p in db.scalars(select(Product).where(Product.tenant_id == tenant_id))}

    inv = defaultdict(float)
    for r in db.scalars(select(Inventory).where(Inventory.tenant_id == tenant_id)):
        inv[(r.store_id, r.variant_id)] += r.quantity
    for t in db.scalars(select(StockTransfer).where(StockTransfer.tenant_id == tenant_id,
                                                    StockTransfer.status == TransferStatus.pending)):
        inv[(t.to_store_id, t.variant_id)] += t.quantity  # incoming accepted transfer
        inv[(t.from_store_id, t.variant_id)] -= t.quantity  # committed to leave the source

    D, SSV = defaultdict(float), defaultdict(float)
    f1 = {}
    for f in db.scalars(select(Forecast).where(Forecast.tenant_id == tenant_id, Forecast.step <= H)):
        k = (f.store_id, f.variant_id)
        D[k] += f.predicted_quantity
        SSV[k] += max(0.0, f.q90_quantity - f.predicted_quantity) ** 2
        if f.step == 1:
            f1[k] = f

    # safety stock over the horizon: weekly (Q0.9 - D) spreads combined assuming independent weeks
    SS = {k: math.sqrt(v) for k, v in SSV.items()}
    Q = defaultdict(float, {k: D[k] + SS[k] for k in D})

    # weeks since last sale per (store, variant), used when forecast demand is ~0
    last_sale = {}
    for st, vid, last in db.execute(
        select(Sale.store_id, SaleItem.variant_id, func.max(Sale.sale_date))
        .join(SaleItem, SaleItem.sale_id == Sale.id)
        .where(Sale.tenant_id == tenant_id, SaleItem.quantity > 0)
        .group_by(Sale.store_id, SaleItem.variant_id)
    ):
        last_sale[(st, vid)] = last

    # elasticity per category from the tenant's own data
    from .forecasting import build_panel, load_sales_frame
    sales = load_sales_frame(db, tenant_id)
    elasticity = md.estimate_elasticity(build_panel(sales)) if not sales.empty else {}

    def transfer_cost(i, j):
        same_city = (stores[i].city or "").strip().lower() == (stores[j].city or "").strip().lower()
        return settings.transfer_cost_per_unit * (1 if same_city else 3)

    # supersede previous pending recommendations
    db.execute(delete(Recommendation).where(Recommendation.tenant_id == tenant_id,
                                            Recommendation.status == RecStatus.pending))
    recs: list[Recommendation] = []
    keys = set(D) | {k for k in inv if inv[k] > 0}
    by_variant = defaultdict(list)
    for (st, vid) in keys:
        if st in stores and vid in variants and variants[vid].is_active:
            by_variant[vid].append(st)

    now = utcnow()
    for vid, store_ids in by_variant.items():
        v = variants[vid]
        p = products[v.product_id]
        price, cost = float(v.current_price), float(p.cost_price)
        unit_margin = price - cost
        I = {s: inv[(s, vid)] for s in store_ids}
        net = {}
        for s in store_ids:
            d, q = D[(s, vid)], Q[(s, vid)]
            ss = max(0.0, q - d)
            net[s] = I[s] - (d + ss)

        # 1) redistribution --------------------------------------------------
        supply = {s: math.floor(n) for s, n in net.items() if n >= 1 and (s, vid) in D}
        supply = {s: min(x, int(I[s])) for s, x in supply.items() if min(x, int(I[s])) > 0}
        deficit = {s: math.ceil(-n) for s, n in net.items() if n < 0 and D[(s, vid)] > 0}
        flows = solve_transport(supply, deficit, {s: unit_margin for s in deficit}, transfer_cost) \
            if supply and deficit else {}
        for (i, j), x in flows.items():
            gain = x * (unit_margin - transfer_cost(i, j))
            fc = f1.get((j, vid))
            drivers = json.loads(fc.drivers) if fc else []
            expl = (
                f"{stores[j].name} is expected to sell about {D[(j, vid)]:.0f} units of {p.name} "
                f"(size {v.size or '-'}) in the next {H} weeks but has only {I[j]:.0f} in stock "
                f"(safety stock {max(0, Q[(j, vid)] - D[(j, vid)]):.0f}). {stores[i].name} has a surplus of "
                f"{supply[i]:.0f} units beyond its own forecast and safety stock. Moving {x} units earns "
                f"{_fmt(unit_margin)} margin per unit saved sale minus {_fmt(transfer_cost(i, j))} transfer cost."
                + _drivers_text(drivers)
            )
            recs.append(Recommendation(
                tenant_id=tenant_id, type=RecType.redistribution, variant_id=vid, source_store_id=i,
                target_store_id=j, quantity=x, explanation=expl, drivers=json.dumps(drivers),
                estimated_impact=round(gain, 2), forecast_id=fc.id if fc else None, run_id=job_id, created_at=now))
            I[i] -= x
            I[j] += x
            net[i] -= x
            net[j] += x

        # 2) markdowns ---------------------------------------------------------
        cat = p.category or "General"
        eps_info = elasticity.get(cat) or {"elasticity": md.default_elasticity(cat), "source": "category default"}
        eps = eps_info["elasticity"]
        for s in store_ids:
            if I[s] <= 0:
                continue
            dbar = D[(s, vid)] / H
            last = last_sale.get((s, vid))
            weeks_idle = (now - last).days / 7 if last else None
            if dbar > 0.05:
                woc = I[s] / dbar
                if woc <= settings.markdown_woc_threshold:
                    continue
                window_demand = dbar * MARKDOWN_WINDOW_WEEKS
                reason = (f"{I[s]:.0f} units in stock cover about {woc:.0f} weeks of forecast demand "
                          f"(threshold {settings.markdown_woc_threshold:.0f} weeks).")
            else:
                # d_bar = 0: no expected demand. Only act on genuinely idle stock.
                if weeks_idle is not None and weeks_idle < 6:
                    continue
                if I[s] < 3:
                    continue
                window_demand = 1.0  # minimal assumed demand at full price over the window
                reason = (f"{I[s]:.0f} units in stock and no forecast demand"
                          + (f" (no sale for {weeks_idle:.0f} weeks)." if weeks_idle else " (never sold here)."))
            opt = md.optimise_markdown(I[s], window_demand, price, cost, eps, settings.markdown_sell_through_target,
                                       settings.markdown_holding_rate)
            if not opt:
                continue
            fc = f1.get((s, vid))
            drivers = json.loads(fc.drivers) if fc else []
            target_txt = ("reaches" if opt["target_reached"] else "gets closest to")
            expl = (
                f"Slow-moving stock at {stores[s].name}: {reason} A {opt['discount'] * 100:.0f}% discount "
                f"(Rs {price:,.0f} -> Rs {opt['new_price']:,.0f}) is the smallest that {target_txt} the "
                f"{settings.markdown_sell_through_target * 100:.0f}% sell-through target over {MARKDOWN_WINDOW_WEEKS} "
                f"weeks: expected sales {opt['sold0']:.1f} -> {opt['sold']:.1f} units, price stays above cost "
                f"(Rs {cost:,.0f}). Price elasticity {eps:.2f} ({eps_info['source']})." + _drivers_text(drivers)
            )
            recs.append(Recommendation(
                tenant_id=tenant_id, type=RecType.markdown, variant_id=vid, source_store_id=s,
                suggested_discount=opt["discount"], quantity=int(I[s]), explanation=expl,
                drivers=json.dumps(drivers), estimated_impact=round(opt["impact"], 2),
                forecast_id=fc.id if fc else None, run_id=job_id, created_at=now))

        # 3) reorders (shortage left after redistribution) ---------------------
        for s in store_ids:
            if net[s] < 0 and D[(s, vid)] > 0:
                qty = math.ceil(-net[s])
                fc = f1.get((s, vid))
                drivers = json.loads(fc.drivers) if fc else []
                expected_lost = max(0.0, D[(s, vid)] - max(I[s], 0))
                impact = min(qty, expected_lost) * unit_margin if expected_lost > 0 else qty * unit_margin * 0.1
                expl = (
                    f"{stores[s].name} needs about {D[(s, vid)]:.0f} units of {p.name} (size {v.size or '-'}) over "
                    f"the next {H} weeks plus {max(0, Q[(s, vid)] - D[(s, vid)]):.0f} safety stock (90% service "
                    f"level), but will have {I[s]:.0f} after any transfers. No other branch has spare stock, so "
                    f"order {qty} units from the supplier. This protects about {_fmt(impact)} of margin."
                    + _drivers_text(drivers)
                )
                recs.append(Recommendation(
                    tenant_id=tenant_id, type=RecType.reorder, variant_id=vid, source_store_id=s, quantity=qty,
                    explanation=expl, drivers=json.dumps(drivers), estimated_impact=round(impact, 2),
                    forecast_id=fc.id if fc else None, run_id=job_id, created_at=now))

    db.add_all(recs)
    counts = defaultdict(int)
    for r in recs:
        counts[r.type.value] += 1
    if recs:
        owners = db.scalars(select(User).where(User.tenant_id == tenant_id, User.role == Role.owner)).all()
        for o in owners:
            notify(db, tenant_id, f"{len(recs)} new recommendations: {counts['redistribution']} transfers, "
                                  f"{counts['markdown']} markdowns, {counts['reorder']} reorders.", o.id)
    db.flush()
    return {"recommendations": len(recs), **counts,
            "elasticity": {k: v["elasticity"] for k, v in elasticity.items()}}
