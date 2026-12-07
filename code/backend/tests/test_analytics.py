"""Forecasting, recommendation engine and recommendation actions (UC-10..UC-13)."""
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
from sqlalchemy import insert, select

from app.database import SessionLocal
from app.models import Forecast, Inventory, Sale, SaleItem, SaleSource
from app.services import forecasting as fc
from app.services.markdown import optimise_markdown
from app.services.recommender import solve_transport

from .conftest import make_product, make_store, set_stock, wait_for


# ----------------------------------------------------------------- unit tests
def test_syntetos_boylan_classes():
    assert fc.classify_series(np.array([5, 6, 5, 7, 6, 5.0])) == "smooth"
    assert fc.classify_series(np.array([1, 30, 2, 25, 1, 40.0])) == "erratic"
    assert fc.classify_series(np.array([0, 0, 3, 0, 0, 3, 0, 0, 3.0])) == "intermittent"
    assert fc.classify_series(np.array([0, 0, 1, 0, 0, 20, 0, 0, 2.0])) == "lumpy"


def test_croston_and_metrics():
    f = fc.croston(np.array([0, 0, 4, 0, 0, 4, 0, 0, 4.0]), 3)
    assert np.allclose(f, f[0]) and 1.0 < f[0] < 2.0
    m = fc.metrics([0, 2, 4], [1, 2, 2])
    assert m["MAE"] == 1.0 and m["MAPE"] == 0.25  # MAPE on non-zero actuals only


def test_transportation_lp():
    flows = solve_transport({"A": 10}, {"B": 4, "C": 8}, {"B": 2000, "C": 2000},
                            lambda i, j: 150 if j == "B" else 2500)  # C is unprofitable
    assert flows == {("A", "B"): 4}


def test_markdown_margin_floor_and_impact():
    r = optimise_markdown(inventory=50, demand=5, price=3000, cost=1200, eps=2.5, sell_through_target=0.3)
    assert r and 3000 * (1 - r["discount"]) >= 1200 and r["impact"] >= 0
    assert optimise_markdown(inventory=50, demand=5, price=1300, cost=1200, eps=2.5) is None  # floor blocks


# ---------------------------------------------------------- integration tests
def _history(tenant_id, stores, variants, weeks=40, rates=None):
    db = SessionLocal()
    rng = np.random.default_rng(1)
    start = datetime.utcnow() - timedelta(weeks=weeks)
    sale_rows, items = [], []
    for w in range(weeks):
        for s in stores:
            for v in variants:
                q = int(rng.poisson((rates or {}).get((s, v), 4)))
                if q:
                    sale_rows.append({"tenant_id": tenant_id, "store_id": s, "source": SaleSource.upload,
                                      "sale_date": start + timedelta(weeks=w, days=2), "total_amount": q * 6500})
                    items.append((v, q))
    ids = db.execute(insert(Sale).returning(Sale.id, sort_by_parameter_order=True), sale_rows).scalars().all()
    db.execute(insert(SaleItem), [{"tenant_id": tenant_id, "sale_id": i, "variant_id": v, "quantity": q,
                                   "unit_price": 6500} for i, (v, q) in zip(ids, items)])
    db.commit()
    db.close()


def _run_forecast(client, h):
    job = client.post("/api/forecasts/run", headers=h).json()
    return wait_for(lambda: (lambda j: j if j["status"] in ("completed", "failed") else None)(
        client.get(f"/api/forecasts/jobs/{job['id']}", headers=h).json()), timeout=300)


def _upgrade(client, h):
    r = client.post("/api/subscription/upgrade", headers=h, json={
        "card_number": "4242424242424242", "expiry": "12/30", "cvv": "123", "name_on_card": "Owner"})
    assert r.status_code == 200


def test_forecast_and_redistribution_flow(client, owner):
    _upgrade(client, owner)
    # not enough data message before any sales
    assert "Not enough data" in client.get("/api/forecasts", headers=owner).json()["message"]
    job = _run_forecast(client, owner)
    assert job["status"] == "failed" and "No sales history" in job["message"]

    tid = client.get("/api/auth/me", headers=owner).json()["tenant_id"]
    a = make_store(client, owner, "Gulberg Branch")
    b = make_store(client, owner, "DHA Branch")
    p = make_product(client, owner, skus=("FC-41", "FC-42"), price=6500, cost=3000)
    v1, v2 = (v["id"] for v in p["variants"])
    _history(tid, [a, b], [v1, v2], rates={(a, v1): 6, (b, v1): 6, (a, v2): 3, (b, v2): 3})
    set_stock(client, owner, a, v1, 80)   # big surplus at Gulberg
    set_stock(client, owner, b, v1, 1)    # DHA almost out
    set_stock(client, owner, a, v2, 20)
    set_stock(client, owner, b, v2, 20)

    job = _run_forecast(client, owner)
    assert job["status"] == "completed", job["message"]
    assert job["metrics"]["model"] == "LightGBM-Tweedie(1.2)"
    rows = client.get("/api/forecasts", headers=owner).json()["rows"]
    assert len(rows) == 4 and all(len(r["steps"]) == 4 for r in rows)
    assert all(s["q90"] >= s["predicted"] for r in rows for s in r["steps"])

    recs = client.get("/api/recommendations?type=redistribution", headers=owner).json()["rows"]
    rec = next(r for r in recs if r["source_store_id"] == a and r["target_store_id"] == b and r["sku"] == "FC-41")
    assert rec["quantity"] > 0 and rec["estimated_impact"] > 0 and "DHA Branch" in rec["explanation"]

    r = client.post(f"/api/recommendations/{rec['id']}/accept", headers=owner, json={})
    assert r.status_code == 200
    tr = r.json()["transfer_id"]
    client.post(f"/api/recommendations/{rec['id']}/dismiss", headers=owner)  # already actioned -> ignored
    stock = {x["store_id"]: x["quantity"] for x in client.get(f"/api/inventory/stock/{v1}", headers=owner).json()}
    assert stock == {a: 80, b: 1}  # pending transfer does not move stock yet
    assert client.post(f"/api/inventory/transfers/{tr}/complete", headers=owner).status_code == 200
    stock = {x["store_id"]: x["quantity"] for x in client.get(f"/api/inventory/stock/{v1}", headers=owner).json()}
    assert stock == {a: 80 - rec["quantity"], b: 1 + rec["quantity"]}


def test_redistribution_accept_rechecks_source_stock(client, owner):
    _upgrade(client, owner)
    tid = client.get("/api/auth/me", headers=owner).json()["tenant_id"]
    a = make_store(client, owner, "Gulberg Branch")
    b = make_store(client, owner, "DHA Branch")
    v = make_product(client, owner, skus=("RC-1",), price=6500, cost=3000)["variants"][0]["id"]
    _history(tid, [a, b], [v], rates={(a, v): 5, (b, v): 5})
    set_stock(client, owner, a, v, 60)
    set_stock(client, owner, b, v, 0)
    assert _run_forecast(client, owner)["status"] == "completed"
    rec = client.get("/api/recommendations?type=redistribution", headers=owner).json()["rows"][0]
    set_stock(client, owner, a, v, 1)  # stock sold in the meantime
    r = client.post(f"/api/recommendations/{rec['id']}/accept", headers=owner, json={})
    assert r.status_code == 409 and "only 1" in r.json()["detail"]


def test_markdown_accept_updates_price_and_failed_forecast_keeps_previous(client, owner):
    _upgrade(client, owner)
    tid = client.get("/api/auth/me", headers=owner).json()["tenant_id"]
    a = make_store(client, owner, "Gulberg Branch")
    v = make_product(client, owner, skus=("MD-1",), price=6500, cost=2000)["variants"][0]["id"]
    _history(tid, [a], [v], rates={(a, v): 1})
    set_stock(client, owner, a, v, 300)  # far more than demand -> slow moving
    assert _run_forecast(client, owner)["status"] == "completed"
    recs = client.get("/api/recommendations?type=markdown", headers=owner).json()["rows"]
    assert recs, "expected a markdown recommendation"
    rec = recs[0]
    r = client.post(f"/api/recommendations/{rec['id']}/accept", headers=owner, json={}).json()
    assert r["new_price"] == round(6500 * (1 - rec["suggested_discount"]), 2)

    # failed forecast run keeps previous forecasts
    db = SessionLocal()
    before = db.scalars(select(Forecast).where(Forecast.tenant_id == tid)).all()
    db.close()
    import app.services.forecasting as F
    orig = F.forecast_panel
    F.forecast_panel = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
    try:
        job = _run_forecast(client, owner)
    finally:
        F.forecast_panel = orig
    assert job["status"] == "failed" and "previous forecasts kept" in job["message"]
    db = SessionLocal()
    after = db.scalars(select(Forecast).where(Forecast.tenant_id == tid)).all()
    db.close()
    assert len(after) == len(before) > 0


def test_short_history_uses_fallback_and_provisional(client, owner):
    _upgrade(client, owner)
    tid = client.get("/api/auth/me", headers=owner).json()["tenant_id"]
    a = make_store(client, owner, "Gulberg Branch")
    v = make_product(client, owner, skus=("SH-1",))["variants"][0]["id"]
    _history(tid, [a], [v], weeks=8)
    job = _run_forecast(client, owner)
    assert job["status"] == "completed"
    rows = client.get("/api/forecasts", headers=owner).json()["rows"]
    assert rows[0]["model"] == "MovingAverage(4)" and rows[0]["provisional"] is True


def test_forecast_can_be_rerun_after_recommendations(client, owner):
    _upgrade(client, owner)
    tid = client.get("/api/auth/me", headers=owner).json()["tenant_id"]
    a = make_store(client, owner, "Gulberg Branch")
    b = make_store(client, owner, "DHA Branch")
    v = make_product(client, owner, skus=("RR-1",), price=6500, cost=3000)["variants"][0]["id"]
    _history(tid, [a, b], [v], rates={(a, v): 5, (b, v): 5})
    set_stock(client, owner, a, v, 60)
    set_stock(client, owner, b, v, 0)
    assert _run_forecast(client, owner)["status"] == "completed"
    rec = client.get("/api/recommendations", headers=owner).json()["rows"][0]
    client.post(f"/api/recommendations/{rec['id']}/dismiss", headers=owner)
    job = _run_forecast(client, owner)
    assert job["status"] == "completed", job["message"]
    hist = client.get("/api/recommendations?status=dismissed", headers=owner).json()["rows"]
    assert any(r["id"] == rec["id"] for r in hist)  # decision history survives re-runs
