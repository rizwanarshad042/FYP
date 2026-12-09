"""Seed demo data.

    python seed.py            # reset DB, create demo tenants, ~70 weeks of sales, run forecast + recommendations
    python seed.py --no-forecast

Demo logins (password for all: Demo@1234, admin: Admin@1234)
    owner@demo.pk     Business Owner, paid plan   (Usman Shoes - 3 Lahore branches)
    manager@demo.pk   Store Manager (Gulberg Branch)
    free@demo.pk      Business Owner, free plan   (Hayyan Apparel)
    admin@stocksense.pk  System Administrator
"""
import argparse
import math
import random
from datetime import date, datetime, timedelta

import numpy as np
from sqlalchemy import insert

from app.config import get_settings
from app.database import Base, SessionLocal, engine
from app.models import (
    Inventory, Payment, Plan, Product, ProductVariant, Role, Sale, SaleItem, SaleSource, Store, Subscription, Tenant,
    User,
)
from app.security import hash_password

RNG = np.random.default_rng(42)
random.seed(42)
TODAY = date.today()
WEEKS = 70

SHOES = [
    # name, category, cost, price, sku prefix, color, weekly base / store, season profile
    ("Classic Oxford Shoe", "Footwear", 3100, 6500, "OXF", "Black", 3.2, "flat"),
    ("Casual Sneaker", "Footwear", 2300, 4800, "SNK", "White", 4.0, "flat"),
    ("Formal Loafer", "Footwear", 2600, 5500, "LOF", "Brown", 2.4, "flat"),
    ("Running Trainer", "Footwear", 2900, 5900, "RUN", "Grey", 2.8, "spring"),
    ("Leather Sandal", "Footwear", 1150, 2800, "SDL", "Tan", 3.0, "summer"),
    ("Ankle Boot", "Footwear", 3700, 7900, "BOT", "Black", 1.6, "winter"),
    ("Peshawari Chappal", "Footwear", 1800, 3900, "PCH", "Brown", 2.2, "eid"),
]
SIZES = ["40", "41", "42", "43", "44"]
SIZE_CURVE = {"40": 0.55, "41": 0.9, "42": 1.25, "43": 1.0, "44": 0.6}
STORES = [("Gulberg Branch", "Lahore", "Main Boulevard, Gulberg III", 1.25),
          ("DHA Branch", "Lahore", "Y Block Commercial, DHA Phase 3", 1.0),
          ("Model Town Branch", "Lahore", "Link Road, Model Town", 0.75)]
# approximate Eid ul Fitr / Eid ul Adha dates around the history window
EIDS = [date(2025, 3, 31), date(2025, 6, 7), date(2026, 3, 20), date(2026, 5, 27)]


def season(profile: str, d: date) -> float:
    doy = d.timetuple().tm_yday
    if profile == "summer":
        return 0.35 + 1.3 * max(0, math.sin((doy - 60) / 365 * 2 * math.pi))
    if profile == "winter":
        return 0.25 + 1.5 * max(0, math.cos((doy - 10) / 365 * 2 * math.pi))
    if profile == "spring":
        return 1 + 0.35 * math.sin((doy - 30) / 365 * 2 * math.pi)
    if profile == "eid":
        boost = max((2.2 if 0 <= (e - d).days <= 14 else 0) for e in EIDS)
        return 0.8 + boost
    return 1 + 0.12 * math.sin(doy / 365 * 2 * math.pi)


def eid_effect(d: date) -> float:
    return 1.6 if any(0 <= (e - d).days <= 10 for e in EIDS) else 1.0


def reset():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)


def make_sales(db, tenant_id, stores, variants, start: date, end: date, user_id=None):
    """variants: list of (variant_obj, product_tuple, store_factor_override)"""
    sale_rows, item_rows = [], []
    d = start
    while d <= end:
        weekday_f = 1.35 if d.weekday() in (5, 6) else 0.9
        for s, sf in stores:
            lines = []
            for v, spec, intro, price_fn in variants:
                if d < intro:
                    continue
                base = spec[6] * sf * SIZE_CURVE.get(v.size, 1) * season(spec[7], d) * eid_effect(d) * weekday_f / 7
                price, disc = price_fn(d)
                lam = base * (1 - disc) ** (-2.2)  # elasticity 2.2 so markdowns are learnable
                q = RNG.poisson(lam)
                if q > 0:
                    lines.append((v.id, int(q), price * (1 - disc)))
                if RNG.random() < 0.004:  # occasional return
                    lines.append((v.id, -1, price))
            random.shuffle(lines)
            while lines:
                k = random.randint(1, 3)
                chunk, lines = lines[:k], lines[k:]
                ts = datetime(d.year, d.month, d.day, random.randint(11, 21), random.randint(0, 59))
                sale_rows.append({"tenant_id": tenant_id, "store_id": s.id, "sale_date": ts,
                                  "source": SaleSource.pos if (end - d).days < 120 else SaleSource.upload,
                                  "total_amount": round(sum(q * p for _, q, p in chunk), 2), "user_id": user_id})
                item_rows.append(chunk)
        d += timedelta(days=1)
    ids = db.execute(insert(Sale).returning(Sale.id, sort_by_parameter_order=True), sale_rows).scalars().all()
    items = [{"tenant_id": tenant_id, "sale_id": sid, "variant_id": vid, "quantity": q, "unit_price": round(p, 2)}
             for sid, chunk in zip(ids, item_rows) for vid, q, p in chunk]
    for i in range(0, len(items), 5000):
        db.execute(insert(SaleItem), items[i:i + 5000])
    return len(ids), len(items)


def seed_demo(db):
    t = Tenant(business_name="Usman Shoes")
    db.add(t)
    db.flush()
    db.add(Subscription(tenant_id=t.id, plan=Plan.free, start_date=TODAY - timedelta(weeks=WEEKS),
                        end_date=TODAY - timedelta(weeks=20)))
    db.add(Subscription(tenant_id=t.id, plan=Plan.paid, start_date=TODAY - timedelta(weeks=20)))
    db.add(Payment(tenant_id=t.id, amount=get_settings().paid_plan_price, card_last4="4242", success=True,
                   message="Demo payment approved"))
    stores = []
    for name, city, addr, f in STORES:
        s = Store(tenant_id=t.id, name=name, city=city, address=addr)
        db.add(s)
        stores.append((s, f))
    db.flush()
    owner = User(tenant_id=t.id, name="Muhammad Usman", email="owner@demo.pk", password_hash=hash_password("Demo@1234"),
                 role=Role.owner)
    mgr = User(tenant_id=t.id, name="Rizwan Arshad", email="manager@demo.pk", password_hash=hash_password("Demo@1234"),
               role=Role.manager, store_id=stores[0][0].id)
    db.add_all([owner, mgr])
    start = TODAY - timedelta(weeks=WEEKS)
    monday0 = start - timedelta(days=start.weekday())
    vlist = []
    for spec in SHOES:
        name, cat, cost, price, pref, color, *_ = spec
        p = Product(tenant_id=t.id, name=name, category=cat, cost_price=cost, selling_price=price)
        db.add(p)
        db.flush()
        # Peshawari chappal launched recently -> short history (fallback / provisional forecasts)
        intro = TODAY - timedelta(weeks=9) if pref == "PCH" else start
        promo = {int(w): float(RNG.choice([0.1, 0.15, 0.2, 0.25]))
                 for w in RNG.choice(range(WEEKS - 3), size=10, replace=False)}

        def price_fn(d, price=price, promo=promo, monday0=monday0):
            return price, promo.get((d - monday0).days // 7, 0.0)  # promos run Mon-Sun
        for sz in SIZES:
            v = ProductVariant(tenant_id=t.id, product_id=p.id, sku=f"{pref}-{color[:3].upper()}-{sz}", size=sz,
                               color=color, current_price=price)
            db.add(v)
            db.flush()
            vlist.append((v, spec, intro, price_fn))
    db.flush()
    n_sales, n_items = make_sales(db, t.id, stores, vlist, start, TODAY - timedelta(days=1), owner.id)

    # current stock with deliberate imbalances so the engine has something to say
    inv_rows = []
    for v, spec, intro, _ in vlist:
        for i, (s, f) in enumerate(stores):
            weekly = spec[6] * f * SIZE_CURVE[v.size] * season(spec[7], TODAY)
            cover = RNG.uniform(5, 9)
            q = weekly * cover
            if spec[4] == "OXF" and v.size in ("42", "43"):
                q = weekly * (14 if i == 2 else 0.3)  # Model Town overstocked, others nearly out
            if spec[4] == "SNK" and v.size == "42" and i == 1:
                q = 0
            if spec[4] == "SDL":
                q = 30 + weekly * 20  # sandals in winter -> slow moving -> markdown
            if spec[4] == "LOF" and v.size in ("41", "42"):
                q = weekly * 0.4  # short everywhere -> reorder
            inv_rows.append({"tenant_id": t.id, "store_id": s.id, "variant_id": v.id, "quantity": int(round(q))})
    db.execute(insert(Inventory), inv_rows)
    return t, n_sales, n_items


def seed_free(db):
    t = Tenant(business_name="Hayyan Apparel")
    db.add(t)
    db.flush()
    db.add(Subscription(tenant_id=t.id, plan=Plan.free))
    s1 = Store(tenant_id=t.id, name="Johar Town Branch", city="Lahore", address="Block G1, Johar Town")
    s2 = Store(tenant_id=t.id, name="Saddar Branch", city="Karachi", address="Zaib-un-Nisa Street")
    db.add_all([s1, s2])
    owner = User(tenant_id=t.id, name="Hayyan Haider", email="free@demo.pk", password_hash=hash_password("Demo@1234"),
                 role=Role.owner)
    db.add(owner)
    db.flush()
    vlist = []
    for name, cost, price, pref, base in [("Cotton Kurta", 1400, 2600, "KUR", 2.5), ("Denim Jeans", 1800, 3400, "JNS", 2.0),
                                          ("Polo Shirt", 900, 1800, "POL", 3.0)]:
        p = Product(tenant_id=t.id, name=name, category="Apparel", cost_price=cost, selling_price=price)
        db.add(p)
        db.flush()
        for sz in ["S", "M", "L", "XL"]:
            v = ProductVariant(tenant_id=t.id, product_id=p.id, sku=f"{pref}-{sz}", size=sz, current_price=price)
            db.add(v)
            db.flush()
            spec = (name, "Apparel", cost, price, pref, "", base, "flat")
            vlist.append((v, spec, TODAY - timedelta(weeks=10), lambda d, price=price: (price, 0.0)))
            for s in (s1, s2):
                db.add(Inventory(tenant_id=t.id, store_id=s.id, variant_id=v.id, quantity=int(RNG.integers(3, 25))))
    SIZE_CURVE.update({"S": 0.7, "M": 1.2, "L": 1.1, "XL": 0.6})
    make_sales(db, t.id, [(s1, 1.0), (s2, 0.8)], vlist, TODAY - timedelta(weeks=10), TODAY - timedelta(days=1), owner.id)
    return t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-forecast", action="store_true")
    args = ap.parse_args()
    reset()
    db = SessionLocal()
    try:
        db.add(User(tenant_id=None, name="System Admin", email="admin@stocksense.pk",
                    password_hash=hash_password("Admin@1234"), role=Role.admin))
        demo, n_sales, n_items = seed_demo(db)
        seed_free(db)
        db.commit()
        print(f"Seeded demo tenant: {n_sales} sales, {n_items} sale lines.")
        if not args.no_forecast:
            from app.services.common import finish_job, start_job
            from app.services.forecasting import run_forecast
            from app.services.recommender import generate
            job = start_job(db, demo.id, "forecast")
            summary = run_forecast(db, demo.id, job.id)
            summary["recommendation_run"] = generate(db, demo.id, job.id)
            db.commit()
            finish_job(db, job.id, True, "Forecast completed (seed)", summary)
            print("Forecast:", {k: v for k, v in summary.items() if k != "evaluation"})
            print("Evaluation:", summary.get("evaluation"))
    finally:
        db.close()


if __name__ == "__main__":
    main()
