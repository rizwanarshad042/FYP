"""Demand forecasting (report Ch. 5).

* weekly series per (store, variant); zero demand only after the series' first appearance
* Syntetos-Boylan classification (ADI 1.32, CV^2 0.49)
* one global LightGBM per tenant, Tweedie (power 1.2), seed 42, early stopping,
  direct multi-step (one model per horizon step) + a 0.9-quantile model for safety stock
* baselines: naive, seasonal naive, MA(4), damped Holt-Winters (52), Croston (alpha 0.1)
* < 12 weeks history -> moving-average fallback; < 26 weeks -> provisional

The pure functions here work on a "panel" DataFrame and are reused by experiments/run_experiments.py.
"""
import json
import warnings
from datetime import date, datetime, timedelta

import lightgbm as lgb
import numpy as np
import pandas as pd

from ..config import get_settings
from ..models import utcnow

settings = get_settings()
SEED = 42

FEATURE_LABELS = {
    **{f"lag_{k}": f"sales {k} week{'s' if k > 1 else ''} ago" for k in range(1, 9)},
    "lag_52": "sales same week last year",
    "roll_mean_4": "average of last 4 weeks", "roll_mean_8": "average of last 8 weeks",
    "roll_mean_12": "average of last 12 weeks",
    "roll_std_4": "volatility (4 weeks)", "roll_std_8": "volatility (8 weeks)", "roll_std_12": "volatility (12 weeks)",
    "zero_share_4": "share of zero-sale weeks (4)", "zero_share_8": "share of zero-sale weeks (8)",
    "zero_share_12": "share of zero-sale weeks (12)",
    "week_of_year": "time of year (week)", "month": "month / season",
    "price": "current price", "rel_price": "price vs usual price", "price_change": "recent price change",
    "age": "how long the item has been sold here", "weeks_since_sale": "weeks since last sale",
    "store": "branch", "product": "product", "category": "category", "size": "size",
}
CAT_FEATURES = ["store", "product", "category", "size"]


# ------------------------------------------------------------------ panel ---
def build_panel(sales: pd.DataFrame, end_week: pd.Timestamp | None = None) -> pd.DataFrame:
    """sales: columns store_id, variant_id, product_id, category, size, date, quantity, unit_price.

    Returns one row per (series, week) from the series' first sale week to end_week.
    """
    s = sales.copy()
    s["date"] = pd.to_datetime(s["date"])
    s["week"] = s["date"].dt.to_period("W-SUN").dt.start_time
    s["qty_pos"] = s["quantity"].clip(lower=0)  # returns are not demand
    s["rev"] = s["qty_pos"] * s["unit_price"]
    agg = s.groupby(["store_id", "variant_id", "week"], as_index=False).agg(
        y=("qty_pos", "sum"), rev=("rev", "sum"))
    agg["price"] = np.where(agg["y"] > 0, agg["rev"] / agg["y"].replace(0, np.nan), np.nan)
    agg = agg.drop(columns="rev")
    if end_week is None:
        end_week = agg["week"].max()
    agg = agg[agg["week"] <= end_week]
    if agg.empty:
        return pd.DataFrame()
    w0 = agg["week"].min()
    agg["w"] = ((agg["week"] - w0).dt.days // 7).astype(int)
    T = int((end_week - w0).days // 7)

    first = agg[agg["y"] > 0].groupby(["store_id", "variant_id"])["w"].min()
    pieces = [pd.DataFrame({"store_id": st, "variant_id": v, "w": np.arange(f, T + 1)})
              for (st, v), f in first.items()]
    panel = pd.concat(pieces, ignore_index=True)
    panel = panel.merge(agg[["store_id", "variant_id", "w", "y", "price"]], how="left",
                        on=["store_id", "variant_id", "w"])
    panel["y"] = panel["y"].fillna(0.0)
    attrs = sales.drop_duplicates("variant_id").set_index("variant_id")[["product_id", "category", "size"]]
    panel = panel.join(attrs, on="variant_id")
    panel["week_date"] = w0 + pd.to_timedelta(panel["w"] * 7, unit="D")
    panel = panel.sort_values(["store_id", "variant_id", "w"]).reset_index(drop=True)
    panel["sid"] = panel.groupby(["store_id", "variant_id"]).ngroup()
    panel["price"] = panel.groupby("sid")["price"].ffill().bfill()
    return panel


def classify_series(y: np.ndarray) -> str:
    """Syntetos-Boylan-Croston classification."""
    nz = y[y > 0]
    if len(nz) == 0:
        return "no-demand"
    adi = len(y) / len(nz)
    cv2 = (nz.std() / nz.mean()) ** 2 if len(nz) > 1 and nz.mean() > 0 else 0.0
    if adi < 1.32:
        return "smooth" if cv2 < 0.49 else "erratic"
    return "intermittent" if cv2 < 0.49 else "lumpy"


# --------------------------------------------------------------- features ---
def base_features(panel: pd.DataFrame) -> pd.DataFrame:
    """Features known at origin week t (everything up to and including t)."""
    p = panel.copy()
    g = p.groupby("sid")["y"]
    for k in range(1, 9):
        p[f"lag_{k}"] = g.shift(k - 1)
    for win in (4, 8, 12):
        p[f"roll_mean_{win}"] = g.transform(lambda x: x.rolling(win, min_periods=1).mean())
        p[f"roll_std_{win}"] = g.transform(lambda x: x.rolling(win, min_periods=2).std())
        p[f"zero_share_{win}"] = (p["y"] == 0).astype(float).groupby(p["sid"]).transform(
            lambda x: x.rolling(win, min_periods=1).mean())
    p["age"] = p["w"] - p.groupby("sid")["w"].transform("min")
    last_sale = p["w"].where(p["y"] > 0).groupby(p["sid"]).ffill()
    p["weeks_since_sale"] = p["w"] - last_sale
    mean_price = p.groupby("variant_id")["price"].transform("mean")
    p["rel_price"] = p["price"] / mean_price
    p["price_change"] = p["price"] / p.groupby("sid")["price"].shift(4) - 1
    p["store"] = p["store_id"].astype("int64")
    p["product"] = p["product_id"].astype("int64")
    p["category"] = p["category"].astype("category").cat.codes.astype("int64")
    p["size"] = p["size"].astype(str).astype("category").cat.codes.astype("int64")
    return p


def horizon_frame(base: pd.DataFrame, h: int) -> pd.DataFrame:
    """Add target y(t+h) and target-dated features for the direct model of step h."""
    f = base.copy()
    g = f.groupby("sid")["y"]
    f["target"] = g.shift(-h)
    f["lag_52"] = g.shift(52 - h)
    tdate = f["week_date"] + pd.Timedelta(days=7 * h)
    f["week_of_year"] = tdate.dt.isocalendar().week.astype(int)
    f["month"] = tdate.dt.month
    return f


FEATURES = ([f"lag_{k}" for k in range(1, 9)] + ["lag_52"]
            + [f"{a}_{w}" for a in ("roll_mean", "roll_std", "zero_share") for w in (4, 8, 12)]
            + ["week_of_year", "month", "price", "rel_price", "price_change", "age", "weeks_since_sale"]
            + CAT_FEATURES)


def _lgb_params(n_rows: int, objective: str = "tweedie") -> dict:
    params = {
        "learning_rate": 0.05, "num_leaves": 31, "min_data_in_leaf": int(max(5, min(20, n_rows // 50))),
        "feature_fraction": 0.9, "bagging_fraction": 0.8, "bagging_freq": 1,
        "seed": SEED, "deterministic": True, "verbose": -1, "num_threads": 4,
    }
    if objective == "tweedie":
        params.update(objective="tweedie", tweedie_variance_power=1.2)
    elif objective == "quantile":
        params.update(objective="quantile", alpha=0.9)
    else:
        params.update(objective=objective)
    return params


def train_direct(base: pd.DataFrame, last_target_w: int, horizon: int, val_weeks: int = 4,
                 objective: str = "tweedie", quantile: bool = True) -> dict:
    """Train one model per step h with targets <= last_target_w, early stopping on the last val_weeks."""
    models = {}
    for h in range(1, horizon + 1):
        f = horizon_frame(base, h)
        f = f[f["target"].notna() & (f["w"] + h <= last_target_w)]
        tw = f["w"] + h
        tr, va = f[tw <= last_target_w - val_weeks], f[tw > last_target_w - val_weeks]
        if len(tr) < 50 or len(va) < 5:
            tr, va = f, None
        entry = {}
        objs = [("mean", objective)] + ([("q90", "quantile")] if quantile else [])
        for key, obj in objs:
            params = _lgb_params(len(tr), obj)
            dtr = lgb.Dataset(tr[FEATURES], tr["target"], categorical_feature=CAT_FEATURES, free_raw_data=False)
            if va is not None:
                dva = lgb.Dataset(va[FEATURES], va["target"], reference=dtr, categorical_feature=CAT_FEATURES)
                m = lgb.train(params, dtr, num_boost_round=800, valid_sets=[dva],
                              callbacks=[lgb.early_stopping(50, verbose=False)])
                best = max(m.best_iteration or 0, 20)
                # refit on all rows (train + val) with the chosen number of iterations
                dall = lgb.Dataset(f[FEATURES], f["target"], categorical_feature=CAT_FEATURES)
                m = lgb.train(params, dall, num_boost_round=best)
            else:
                m = lgb.train(params, dtr, num_boost_round=200)
            entry[key] = m
        models[h] = entry
    return models


def predict_direct(models: dict, base: pd.DataFrame, origin_w: int, with_drivers: bool = True):
    """Predict steps 1..H from origin_w for every series that exists at origin_w."""
    out = []
    drivers = {}
    for h, entry in models.items():
        f = horizon_frame(base, h)
        f = f[f["w"] == origin_w]
        if f.empty:
            continue
        mean = np.clip(entry["mean"].predict(f[FEATURES]), 0, None)
        q90 = np.clip(entry["q90"].predict(f[FEATURES]), 0, None) if "q90" in entry else mean * 1.5
        q90 = np.maximum(q90, mean)
        out.append(pd.DataFrame({"sid": f["sid"].values, "step": h, "pred": mean, "q90": q90}))
        if with_drivers and h == 1:
            contrib = entry["mean"].predict(f[FEATURES], pred_contrib=True)[:, :-1]
            for sid, row in zip(f["sid"].values, contrib):
                top = np.argsort(-np.abs(row))[:3]
                drivers[int(sid)] = [{"feature": FEATURES[i], "label": FEATURE_LABELS.get(FEATURES[i], FEATURES[i]),
                                      "effect": "up" if row[i] > 0 else "down", "weight": round(float(row[i]), 3)}
                                     for i in top if abs(row[i]) > 1e-6]
    return (pd.concat(out, ignore_index=True) if out else pd.DataFrame(columns=["sid", "step", "pred", "q90"])), drivers


# --------------------------------------------------------------- baselines ---
def naive(y, h):
    return np.full(h, y[-1] if len(y) else 0.0)


def seasonal_naive(y, h, m=52):
    if len(y) < m:
        return naive(y, h)
    return np.array([y[len(y) - m + (i % m)] for i in range(h)], dtype=float)


def moving_average(y, h, k=4):
    return np.full(h, float(np.mean(y[-k:])) if len(y) else 0.0)


def croston(y, h, alpha=0.1):
    y = np.asarray(y, dtype=float)
    nz = np.flatnonzero(y > 0)
    if len(nz) == 0:
        return np.zeros(h)
    z, p, q = y[nz[0]], float(nz[0] + 1), 1
    for t in range(nz[0] + 1, len(y)):
        if y[t] > 0:
            z += alpha * (y[t] - z)
            p += alpha * (q - p)
            q = 1
        else:
            q += 1
    return np.full(h, z / p)


def holt_winters(y, h):
    from statsmodels.tsa.holtwinters import ExponentialSmoothing
    y = np.asarray(y, dtype=float)
    if len(y) < 10 or y.sum() == 0:
        return moving_average(y, h)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            if len(y) >= 104:
                m = ExponentialSmoothing(y, trend="add", damped_trend=True, seasonal="add",
                                         seasonal_periods=52, initialization_method="estimated").fit()
            else:
                m = ExponentialSmoothing(y, trend="add", damped_trend=True,
                                         initialization_method="estimated").fit()
            return np.clip(m.forecast(h), 0, None)
        except Exception:
            return moving_average(y, h)


BASELINES = {
    "Naive": naive, "SeasonalNaive": seasonal_naive, "MovingAverage(4)": moving_average,
    "HoltWinters(damped)": holt_winters, "Croston(0.1)": croston,
}


def metrics(actual, pred) -> dict:
    a, p = np.asarray(actual, float), np.asarray(pred, float)
    err = a - p
    nz = a != 0
    return {
        "RMSE": float(np.sqrt(np.mean(err ** 2))) if len(a) else None,
        "MAE": float(np.mean(np.abs(err))) if len(a) else None,
        "WAPE": float(np.abs(err).sum() / a.sum()) if a.sum() > 0 else None,
        "MAPE": float(np.mean(np.abs(err[nz] / a[nz]))) if nz.any() else None,  # non-zero actuals only
    }


def evaluate(panel: pd.DataFrame, horizon: int, objective: str = "tweedie", max_hw_series: int = 300,
             base: pd.DataFrame | None = None) -> dict:
    """Hold out the last `horizon` weeks; compare LightGBM against the baselines."""
    T = int(panel["w"].max())
    cutoff = T - horizon
    if base is None:
        base = base_features(panel)
    hist = panel[panel["w"] <= cutoff]
    actual = panel[(panel["w"] > cutoff)][["sid", "w", "y"]]
    sids = hist.groupby("sid")["w"].max()
    sids = sids[sids == cutoff].index  # series alive at cutoff
    actual = actual[actual["sid"].isin(sids)]
    results = {}
    models = train_direct(base[base["w"] <= cutoff], cutoff, horizon, objective=objective, quantile=False)
    pred, _ = predict_direct(models, base, cutoff, with_drivers=False)
    pred["w"] = cutoff + pred["step"]
    m = actual.merge(pred, on=["sid", "w"], how="inner")
    results["LightGBM (global)"] = metrics(m["y"], m["pred"])

    ys = {sid: g["y"].to_numpy() for sid, g in hist[hist["sid"].isin(sids)].groupby("sid")}
    act = {sid: g.sort_values("w")["y"].to_numpy() for sid, g in actual.groupby("sid")}
    rng = np.random.default_rng(SEED)
    hw_sids = set(rng.choice(list(ys), size=min(max_hw_series, len(ys)), replace=False)) if ys else set()
    for name, fn in BASELINES.items():
        A, P = [], []
        for sid, y in ys.items():
            if name.startswith("Holt") and sid not in hw_sids:
                continue
            a = act.get(sid)
            if a is None:
                continue
            A.append(a)
            P.append(fn(y, len(a)))
        if A:
            results[name] = metrics(np.concatenate(A), np.concatenate(P))
    return results


def fallback_forecast(y: np.ndarray, horizon: int) -> tuple[np.ndarray, np.ndarray]:
    ma = moving_average(y, horizon, k=min(4, len(y)))
    sd = float(np.std(y[-8:])) if len(y) >= 2 else float(ma[0])
    q90 = ma + max(1.2816 * sd, 1.2816 * np.sqrt(ma[0]))
    return ma, q90


def forecast_panel(panel: pd.DataFrame, horizon: int, do_evaluate: bool = True) -> dict:
    """Full pipeline on a panel: returns per-series forecasts, classes, drivers and metrics."""
    T = int(panel["w"].max())
    n_weeks = T - int(panel["w"].min()) + 1
    base = base_features(panel)
    classes = {int(sid): classify_series(g["y"].to_numpy()) for sid, g in panel.groupby("sid")}
    ages = base[base["w"] == T].set_index("sid")["age"] + 1  # weeks of history per live series

    use_lgb = n_weeks >= settings.min_history_weeks and (ages >= settings.min_history_weeks).sum() >= 1 \
        and len(panel) >= 150
    result = {"forecasts": [], "classes": classes, "drivers": {}, "metrics": {}, "model": "MovingAverage(4)"}
    lgb_pred = pd.DataFrame()
    if use_lgb:
        if do_evaluate and n_weeks >= settings.min_history_weeks + horizon + 4:
            try:
                result["metrics"] = evaluate(panel, horizon, base=base)
            except Exception as e:  # evaluation must never block forecasting
                result["metrics"] = {"error": str(e)}
        models = train_direct(base, T, horizon)
        lgb_pred, result["drivers"] = predict_direct(models, base, T)
        result["model"] = "LightGBM-Tweedie(1.2)"

    hist = {int(sid): g["y"].to_numpy() for sid, g in panel.groupby("sid")}
    for sid, age in ages.items():
        sid = int(sid)
        provisional = age < settings.provisional_history_weeks
        if use_lgb and age >= settings.min_history_weeks:
            rows = lgb_pred[lgb_pred["sid"] == sid].sort_values("step")
            for r in rows.itertuples():
                result["forecasts"].append((sid, int(r.step), float(r.pred), float(r.q90),
                                            "LightGBM-Tweedie(1.2)", provisional))
        else:
            mean, q90 = fallback_forecast(hist[sid], horizon)
            for h in range(horizon):
                result["forecasts"].append((sid, h + 1, float(mean[h]), float(q90[h]), "MovingAverage(4)", True))
    return result


# ------------------------------------------------------------- DB runner ---
def load_sales_frame(db, tenant_id: int) -> pd.DataFrame:
    from sqlalchemy import select
    from ..models import Product, ProductVariant, Sale, SaleItem
    rows = db.execute(
        select(Sale.store_id, SaleItem.variant_id, ProductVariant.product_id, Product.category,
               ProductVariant.size, Sale.sale_date, SaleItem.quantity, SaleItem.unit_price)
        .join(SaleItem, SaleItem.sale_id == Sale.id)
        .join(ProductVariant, ProductVariant.id == SaleItem.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(Sale.tenant_id == tenant_id)
    ).all()
    df = pd.DataFrame(rows, columns=["store_id", "variant_id", "product_id", "category", "size", "date",
                                     "quantity", "unit_price"])
    df["unit_price"] = df["unit_price"].astype(float)
    return df


class NotEnoughData(Exception):
    pass


def run_forecast(db, tenant_id: int, job_id: int | None = None) -> dict:
    """Generate forecasts for a tenant and replace the previous ones atomically."""
    from sqlalchemy import delete, update
    from ..models import Forecast, Recommendation

    sales = load_sales_frame(db, tenant_id)
    if sales.empty:
        raise NotEnoughData("No sales history yet. Record sales in POS or upload historical data.")
    today = pd.Timestamp(date.today())
    last_complete = (today - pd.Timedelta(days=today.weekday())) - pd.Timedelta(days=7)
    data_last = pd.to_datetime(sales["date"]).dt.to_period("W-SUN").dt.start_time.max()
    end_week = min(last_complete, data_last)
    panel = build_panel(sales, end_week)
    if panel.empty or panel["w"].max() - panel["w"].min() + 1 < 4:
        raise NotEnoughData("Not enough sales history to forecast (need at least 4 weeks).")

    H = settings.forecast_horizon_weeks
    res = forecast_panel(panel, H)
    key = panel.drop_duplicates("sid").set_index("sid")[["store_id", "variant_id"]]
    origin = end_week
    now = utcnow()
    objs = []
    for sid, step, pred, q90, model_name, prov in res["forecasts"]:
        st, v = key.loc[sid]
        objs.append(Forecast(
            tenant_id=tenant_id, store_id=int(st), variant_id=int(v),
            period_start=(origin + pd.Timedelta(days=7 * step)).date(), horizon="weekly", step=step,
            predicted_quantity=round(pred, 3), q90_quantity=round(q90, 3), model_name=model_name,
            is_provisional=bool(prov), demand_class=res["classes"].get(sid, ""),
            drivers=json.dumps(res["drivers"].get(sid, [])), run_id=job_id, generated_at=now,
        ))
    # replace previous forecasts only now that the new run succeeded (NFR).
    # Past recommendations keep their explanation/drivers text but drop the link to the old forecast row.
    db.execute(update(Recommendation).where(Recommendation.tenant_id == tenant_id).values(forecast_id=None))
    db.execute(delete(Forecast).where(Forecast.tenant_id == tenant_id))
    db.add_all(objs)
    db.flush()
    class_counts = pd.Series(list(res["classes"].values())).value_counts().to_dict()
    return {
        "series": int(len(key)), "forecasts": len(objs), "model": res["model"],
        "history_weeks": int(panel["w"].max() - panel["w"].min() + 1),
        "origin_week": origin.date().isoformat(), "classes": class_counts, "evaluation": res["metrics"],
    }
