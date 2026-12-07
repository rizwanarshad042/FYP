"""Chapter 8 experiments.

    python -m experiments.run_experiments                       # synthetic multi-branch footwear data
    python -m experiments.run_experiments --m5 path/to/m5 --items 150 --stores CA_1,CA_2,CA_3

M5 folder must contain sales_train_evaluation.csv, calendar.csv, sell_prices.csv (Kaggle M5 Forecasting).
Experiments:
  E1  LightGBM (global, Tweedie) vs naive, seasonal naive, MA(4), Holt-Winters (damped), Croston
  E2  global model vs per-series models
  E3  length of training history
  E4  loss function: Tweedie(1.2) vs Poisson vs L2
  E5  recommendation backtest: no action vs LP redistribution (lost sales, dead stock, sell-through)
Results: experiments/results.json and experiments/results.md
"""
import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.services import forecasting as fc  # noqa: E402
from app.services.recommender import solve_transport  # noqa: E402

OUT = Path(__file__).resolve().parent
H = 4


# ------------------------------------------------------------------- data ---
def synthetic_sales(weeks=104, n_products=12, n_stores=3, seed=42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    sizes = ["40", "41", "42", "43", "44"]
    curve = np.array([0.55, 0.9, 1.25, 1.0, 0.6])
    rows = []
    vid = 0
    start = pd.Timestamp("2024-01-01")
    for p in range(n_products):
        base = rng.uniform(0.8, 5)
        phase = rng.uniform(0, 2 * np.pi)
        amp = rng.uniform(0, 0.6)
        price = float(rng.choice([2800, 3900, 4800, 5500, 6500, 7900]))
        intro = int(rng.choice([0, 0, 0, 20, 40]))
        for si, sz in enumerate(sizes):
            vid += 1
            for st in range(n_stores):
                sf = [1.25, 1.0, 0.75][st % 3]
                for w in range(intro, weeks):
                    disc = 0.2 if rng.random() < 0.08 else 0.0
                    lam = base * sf * curve[si] * (1 + amp * np.sin(2 * np.pi * w / 52 + phase)) * (1 - disc) ** -2
                    q = rng.poisson(lam)
                    if q:
                        rows.append((st + 1, vid, p + 1, f"cat{p % 3}", sz, start + pd.Timedelta(weeks=w), q,
                                     price * (1 - disc)))
    return pd.DataFrame(rows, columns=["store_id", "variant_id", "product_id", "category", "size", "date",
                                       "quantity", "unit_price"])


def m5_sales(path: Path, n_items: int, stores: list[str], seed=42) -> pd.DataFrame:
    sales = pd.read_csv(path / "sales_train_evaluation.csv")
    cal = pd.read_csv(path / "calendar.csv", usecols=["d", "date", "wm_yr_wk"])
    prices = pd.read_csv(path / "sell_prices.csv")
    sales = sales[sales["store_id"].isin(stores)]
    rng = np.random.default_rng(seed)
    items = rng.choice(sales["item_id"].unique(), size=min(n_items, sales["item_id"].nunique()), replace=False)
    sales = sales[sales["item_id"].isin(items)]
    dcols = [c for c in sales.columns if c.startswith("d_")]
    long = sales.melt(id_vars=["item_id", "dept_id", "store_id"], value_vars=dcols, var_name="d", value_name="quantity")
    long = long[long["quantity"] > 0].merge(cal, on="d")
    long = long.merge(prices, on=["store_id", "item_id", "wm_yr_wk"], how="left")
    smap = {s: i + 1 for i, s in enumerate(stores)}
    imap = {s: i + 1 for i, s in enumerate(sorted(items))}
    return pd.DataFrame({
        "store_id": long["store_id"].map(smap), "variant_id": long["item_id"].map(imap),
        "product_id": long["item_id"].map(imap), "category": long["dept_id"], "size": "",
        "date": pd.to_datetime(long["date"]), "quantity": long["quantity"],
        "unit_price": long["sell_price"].fillna(long.groupby("item_id")["sell_price"].transform("median")).fillna(1.0),
    })


# ------------------------------------------------------------ experiments ---
def e2_global_vs_local(panel, n_series=30):
    T = int(panel["w"].max())
    cutoff = T - H
    base = fc.base_features(panel)
    rng = np.random.default_rng(42)
    alive = panel[panel["w"] == cutoff]["sid"].unique()
    pick = rng.choice(alive, size=min(n_series, len(alive)), replace=False)
    glob = fc.train_direct(base[base["w"] <= cutoff], cutoff, H, quantile=False)
    gp, _ = fc.predict_direct(glob, base, cutoff, with_drivers=False)
    A, G, L = [], [], []
    for sid in pick:
        b = base[(base["sid"] == sid)]
        try:
            loc = fc.train_direct(b[b["w"] <= cutoff], cutoff, H, quantile=False)
            lp, _ = fc.predict_direct(loc, b, cutoff, with_drivers=False)
        except Exception:
            continue
        act = panel[(panel["sid"] == sid) & (panel["w"] > cutoff)].sort_values("w")["y"].to_numpy()
        g = gp[gp["sid"] == sid].sort_values("step")["pred"].to_numpy()
        lpv = lp.sort_values("step")["pred"].to_numpy()
        n = min(len(act), len(g), len(lpv))
        A.append(act[:n]); G.append(g[:n]); L.append(lpv[:n])
    A, G, L = map(np.concatenate, (A, G, L))
    return {"global": fc.metrics(A, G), "per-series": fc.metrics(A, L), "series": len(pick)}


def e3_history_length(panel):
    T = int(panel["w"].max())
    out = {}
    for keep in (26, 52, 78, None):
        p = panel if keep is None else panel[panel["w"] > T - H - keep]
        if keep is not None and p["w"].nunique() < keep:
            continue
        try:
            out["all" if keep is None else f"{keep} weeks"] = fc.evaluate(p, H)["LightGBM (global)"]
        except Exception as e:
            out[f"{keep}"] = {"error": str(e)}
    return out


def e4_loss(panel):
    base = fc.base_features(panel)
    return {name: fc.evaluate(panel, H, objective=obj, base=base)["LightGBM (global)"]
            for name, obj in [("Tweedie(1.2)", "tweedie"), ("Poisson", "poisson"), ("L2 (MSE)", "regression")]}


def e5_backtest(panel, unit_cost_ratio=0.55, transfer_cost=0.03, seed=42):
    """Initial stock = random cover of actual demand; compare no action vs LP transfers over the next H weeks."""
    T = int(panel["w"].max())
    cutoff = T - H
    base = fc.base_features(panel)
    models = fc.train_direct(base[base["w"] <= cutoff], cutoff, H)
    pred, _ = fc.predict_direct(models, base, cutoff, with_drivers=False)
    key = panel.drop_duplicates("sid").set_index("sid")[["store_id", "variant_id"]]
    pred = pred.join(key, on="sid")
    D = pred.groupby(["variant_id", "store_id"])["pred"].sum()
    SS = pred.assign(s=(pred["q90"] - pred["pred"]).clip(lower=0) ** 2).groupby(["variant_id", "store_id"])["s"].sum() ** 0.5
    actual = panel[panel["w"] > cutoff].groupby(["variant_id", "store_id"])["y"].sum()
    price = panel.groupby("variant_id")["price"].median()
    rng = np.random.default_rng(seed)
    res = {"no_action": dict(lost=0.0, dead=0.0, sold=0.0, stock=0.0, margin=0.0),
           "redistribution": dict(lost=0.0, dead=0.0, sold=0.0, stock=0.0, margin=0.0)}
    moved = 0
    for vid, g in D.groupby(level=0):
        stores = [s for _, s in g.index]
        if len(stores) < 2:
            continue
        p = float(price.get(vid, 1.0))
        m = p * (1 - unit_cost_ratio)
        inv = {s: float(rng.poisson(max(actual.get((vid, s), 0), 0.5) * rng.choice([0.2, 0.6, 1.0, 1.8, 3.0])))
               for s in stores}
        net = {s: inv[s] - (D[(vid, s)] + SS.get((vid, s), 0)) for s in stores}
        supply = {s: min(math.floor(n), int(inv[s])) for s, n in net.items() if n >= 1}
        demand = {s: math.ceil(-n) for s, n in net.items() if n < 0}
        flows = solve_transport(supply, demand, {s: m for s in demand}, lambda i, j: p * transfer_cost) \
            if supply and demand else {}
        after = dict(inv)
        for (i, j), x in flows.items():
            after[i] -= x
            after[j] += x
            moved += x
        for name, stock in (("no_action", inv), ("redistribution", after)):
            for s in stores:
                a = float(actual.get((vid, s), 0))
                sold = min(stock[s], a)
                r = res[name]
                r["sold"] += sold
                r["lost"] += a - sold
                r["dead"] += stock[s] - sold
                r["stock"] += stock[s]
                r["margin"] += sold * m
        res["redistribution"]["margin"] -= sum(flows.values()) * p * transfer_cost  # transfer cost
    for name, r in res.items():
        r["sell_through"] = r["sold"] / r["stock"] if r["stock"] else None
    res["units_moved"] = moved
    return res


def to_markdown(results: dict) -> str:
    lines = [f"# StockSense experiments ({results['dataset']})", "",
             f"Series: {results['series']}, weeks: {results['weeks']}, horizon: {H} weeks", ""]

    def table(title, d):
        lines.extend([f"## {title}", "", "| Model | RMSE | MAE | WAPE | MAPE (non-zero) |", "|---|---|---|---|---|"])
        for k, m in d.items():
            if isinstance(m, dict) and "RMSE" in m:
                f = lambda x: "-" if x is None else f"{x:.3f}"
                lines.append(f"| {k} | {f(m['RMSE'])} | {f(m['MAE'])} | {f(m['WAPE'])} | {f(m['MAPE'])} |")
        lines.append("")
    table("E1 LightGBM vs baselines", results["E1"])
    table("E2 Global vs per-series", {k: v for k, v in results["E2"].items() if k != "series"})
    table("E3 Training history length", results["E3"])
    table("E4 Loss function", results["E4"])
    b = results["E5"]
    lines.extend(["## E5 Recommendation backtest", "", "| Policy | Lost sales (units) | Dead stock (units) | Sell-through | Margin (Rs) |",
                  "|---|---|---|---|---|"])
    for k in ("no_action", "redistribution"):
        r = b[k]
        lines.append(f"| {k} | {r['lost']:.0f} | {r['dead']:.0f} | {r['sell_through']:.1%} | {r['margin']:,.0f} |")
    lines.append(f"\nUnits moved by LP transfers: {b['units_moved']}\n")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--m5", type=Path)
    ap.add_argument("--items", type=int, default=150)
    ap.add_argument("--stores", default="CA_1,CA_2,CA_3")
    args = ap.parse_args()
    t0 = time.time()
    if args.m5:
        sales = m5_sales(args.m5, args.items, args.stores.split(","))
        dataset = f"M5 ({args.items} items, stores {args.stores})"
    else:
        sales = synthetic_sales()
        dataset = "synthetic multi-branch footwear"
    panel = fc.build_panel(sales)
    print(f"Panel: {panel['sid'].nunique()} series, {panel['w'].nunique()} weeks")
    print("Demand classes:", pd.Series([fc.classify_series(g['y'].to_numpy())
                                         for _, g in panel.groupby('sid')]).value_counts().to_dict())
    results = {"dataset": dataset, "series": int(panel["sid"].nunique()), "weeks": int(panel["w"].nunique())}
    print("E1 ..."); results["E1"] = fc.evaluate(panel, H)
    print("E2 ..."); results["E2"] = e2_global_vs_local(panel)
    print("E3 ..."); results["E3"] = e3_history_length(panel)
    print("E4 ..."); results["E4"] = e4_loss(panel)
    print("E5 ..."); results["E5"] = e5_backtest(panel)
    results["seconds"] = round(time.time() - t0, 1)
    (OUT / "results.json").write_text(json.dumps(results, indent=2, default=float))
    md = to_markdown(results)
    (OUT / "results.md").write_text(md, encoding="utf-8")
    print(md)


if __name__ == "__main__":
    main()
