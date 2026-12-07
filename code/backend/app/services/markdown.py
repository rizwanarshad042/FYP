"""Markdown optimisation (report Ch. 5.6).

Flag when weeks-of-cover WOC = I / d_bar > T. Search d in {5%..50%} step 5%:
    D(d) = D * (1-d)^(-eps),  Sold(d) = min(I, D(d))
choose the smallest d that reaches the sell-through target subject to
    p(1-d) >= c (margin floor)  and  Sold(d)(p(1-d)-c) >= Sold(0)(p-c) (no expected-margin loss).
Impact = Sold(d)(p(1-d)-c) - Sold(0)(p-c).
eps is estimated by log-log regression on the tenant's own prices when there is enough variation.
"""
import numpy as np
import pandas as pd
from scipy.optimize import minimize_scalar

DISCOUNT_GRID = [round(0.05 * k, 2) for k in range(1, 11)]
DEFAULT_ELASTICITY = {"footwear": 1.6, "shoes": 1.6, "apparel": 1.8, "clothing": 1.8, "accessories": 1.4}
CONSERVATIVE_ELASTICITY = 1.5


def estimate_elasticity(panel: pd.DataFrame) -> dict[str, dict]:
    """Per-category price elasticity from a log-log regression with series fixed effects."""
    out = {}
    if panel is None or panel.empty:
        return out
    p = panel.sort_values(["sid", "w"]).copy()
    # local demand level from the surrounding weeks (excluding the week itself) removes seasonality/trend
    p["ref_price"] = p.groupby("sid")["price"].transform("median")
    regular = (p["price"] / p["ref_price"] - 1).abs() < 0.03
    p["y_reg"] = p["y"].where(regular)  # level is estimated from regular-price weeks only
    gy = p.groupby("sid")["y_reg"]
    past = gy.transform(lambda x: x.shift(1).rolling(6, min_periods=3).mean())
    fut = gy.transform(lambda x: x[::-1].shift(1).rolling(6, min_periods=3).mean()[::-1])
    p["level"] = (past + fut) / 2
    df = p[(p["price"] > 0) & (p["level"] > 0)]
    for cat, g in df.groupby("category"):
        y = g["y"].to_numpy(float)
        lvl = g["level"].to_numpy(float)
        lp = np.log(g["price"].to_numpy(float) / g["ref_price"].to_numpy(float))
        if len(g) >= 30 and lp.std() > 0.02 and (np.abs(lp) > 0.05).sum() >= 10:
            # log-log demand model  E[y] = level * (p/p_ref)^(-eps), fitted by Poisson maximum likelihood
            # (keeps zero-sale weeks, which a plain OLS on log(y) has to drop)
            nll = lambda e: float(np.sum(lvl * np.exp(-e * lp) + e * lp * y))
            eps = float(minimize_scalar(nll, bounds=(0.0, 6.0), method="bounded").x)
            if 0.3 <= eps <= 5:
                out[str(cat)] = {"elasticity": round(eps, 3), "source": "estimated from your sales", "n": len(g)}
                continue
        out[str(cat)] = {"elasticity": default_elasticity(str(cat)), "source": "conservative category default",
                         "n": len(g)}
    return out


def default_elasticity(category: str) -> float:
    return DEFAULT_ELASTICITY.get(category.strip().lower(), CONSERVATIVE_ELASTICITY)


def optimise_markdown(inventory: float, demand: float, price: float, cost: float, eps: float,
                      sell_through_target: float = 0.6, holding_rate: float = 0.0) -> dict | None:
    """demand = expected units sold over the markdown window at full price.

    holding_rate (h) charges h * c for every unit still unsold at the end of the window
    (capital tied up / obsolescence risk). With h = 0 this is exactly the report's formula
    Impact = Sold(d)(p(1-d)-c) - Sold(0)(p-c).
    """
    if inventory <= 0 or price <= 0:
        return None
    sold0 = min(inventory, demand)
    margin0 = sold0 * (price - cost) - holding_rate * cost * (inventory - sold0)
    feasible = []
    for d in DISCOUNT_GRID:
        unit_margin = price * (1 - d) - cost
        if unit_margin < 0:  # margin floor p(1-d) >= c
            break
        dd = demand * (1 - d) ** (-eps)
        sold = min(inventory, dd)
        impact = sold * unit_margin - holding_rate * cost * (inventory - sold) - margin0
        if impact < 0:
            continue
        feasible.append({"discount": d, "sold": sold, "sell_through": sold / inventory, "impact": impact,
                         "new_price": round(price * (1 - d), 2)})
        if sold / inventory >= sell_through_target:
            return {**feasible[-1], "target_reached": True, "sold0": sold0}
    best = max((f for f in feasible if f["impact"] > 0), key=lambda f: f["impact"], default=None)
    if best:
        return {**best, "target_reached": False, "sold0": sold0}
    return None
