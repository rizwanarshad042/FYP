# StockSense (FYP F26-131)

A multi-tenant SaaS for small multi-branch retailers that sell items in sizes (footwear, clothing). It covers POS, inventory, uploading past sales, demand forecasting (LightGBM), and stock recommendations: redistribution, markdown and reorder.

- **Backend:** Python FastAPI, SQLAlchemy, PostgreSQL (SQLite fallback), pandas/openpyxl, LightGBM, statsmodels, SciPy
- **Frontend:** Next.js (App Router) and Recharts

## Run it

### 1. Backend (http://localhost:8000, API docs at /docs)

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env            # then set JWT_SECRET (and DATABASE_URL for PostgreSQL)
python seed.py                    # demo data, ~70 weeks of sales, forecast and recommendations (~15 s)
uvicorn app.main:app --port 8000
```

**PostgreSQL:** create a database called `stocksense`, then set this in `.env`:

`DATABASE_URL=postgresql+psycopg://postgres:<password>@localhost:5432/stocksense`

If you don't set it, a local SQLite file is used.

### 2. Frontend (http://localhost:3000)

```bash
cd frontend
npm install
npm run dev                        # or: npm run build && npm start
```

Set `NEXT_PUBLIC_API_URL` if the API is not on `http://localhost:8000`.

### Demo accounts

| Role | Email | Password |
|---|---|---|
| Business owner, paid plan (Usman Shoes, 3 Lahore branches) | owner@demo.pk | Demo@1234 |
| Store manager (Gulberg Branch only) | manager@demo.pk | Demo@1234 |
| Business owner, free plan (Hayyan Apparel) | free@demo.pk | Demo@1234 |
| System administrator | admin@stocksense.pk | Admin@1234 |

For the simulated payment, card `4242 4242 4242 4242` succeeds and `4000 0000 0000 0002` is declined.

### Tests and experiments

```bash
cd backend
python -m pytest -q                                   # 23 tests, including tenant isolation, POS < 2 s, 100k-row upload < 5 min
python -m experiments.run_experiments                 # Chapter 8 experiments on synthetic data
python -m experiments.run_experiments --m5 <folder>   # on Kaggle M5 data (sales_train_evaluation.csv, calendar.csv, sell_prices.csv)
```

Results are written to `backend/experiments/results.md` and `results.json`.

## Use cases → code

| UC | Feature | Backend | Frontend |
|---|---|---|---|
| 01–02 | Register (tenant + Free subscription + owner in one transaction), login, suspended-tenant block | `routers/auth.py` | `/signup`, `/login` |
| 03 | Stores; a store with sales history is archived, not deleted | `routers/stores.py` | `/stores` |
| 04 | Invite store managers (duplicate email rejected), one store each | `routers/users.py` | `/team` |
| 05 | Products and size/colour variants; SKU unique per tenant | `routers/products.py` | `/products` |
| 06 | Inventory adjustment with reason; negative quantity rejected; audit log | `routers/inventory.py` | `/inventory` |
| 07 | POS: sale, items and stock decrement in one transaction; insufficient-stock warning; stock across branches | `routers/pos.py` | `/pos`, `/sales` |
| 08 | CSV/Excel upload: column mapping, date format, validation and normalisation (Medium→M), report, approval, import in one transaction | `services/ingestion.py`, `routers/uploads.py` | `/upload` |
| 09 | Dashboard KPIs and alerts, upgrade prompt, no-data prompt | `routers/dashboard.py` | `/dashboard` |
| 10 | Weekly/monthly forecasts with a 90% upper bound, drivers, "not enough data" message | `services/forecasting.py`, `routers/forecasts.py` | `/forecasts` |
| 11 | Redistribution; source stock re-checked on accept; StockTransfer goes Pending → Completed | `services/recommender.py`, `routers/recommendations.py` | `/recommendations`, `/transfers` |
| 12 | Markdown; accepting it updates `current_price` | `services/markdown.py` | `/recommendations` |
| 13 | Reorder; creates a purchase order, or dismiss | `services/recommender.py` | `/recommendations`, `/transfers` |
| 14 | Upgrade with simulated payment (a failure keeps the plan); downgrade keeps all data | `routers/subscription.py` | `/subscription` |
| 15 | Admin suspends or reactivates tenants and never sees sales | `routers/admin.py` | `/admin` |

## Methodology (Chapter 5) as implemented

- **Series:** sales are aggregated by week per (store, variant). Zero weeks count only after the first sale. Returns are excluded from demand.
- **Classification:** Syntetos–Boylan, with ADI 1.32 and CV² 0.49.
- **Model:** one global LightGBM per tenant using direct multi-step (one model per week ahead).
  - Objective: Tweedie, power 1.2; seed 42; early stopping on the last 4 weeks, then a refit on all data.
  - A separate 0.9-quantile model gives the upper bound used for safety stock.
- **Features:** lags 1–8 and 52; rolling mean, standard deviation and zero-share over 4, 8 and 12 weeks; week of year; month; price, relative price and price change; series age; weeks since last sale; store, product, category and size.
- **Explanations:** the top three `pred_contrib` drivers for each item.
- **Short history:**
  - Under 12 weeks: MA(4) fallback.
  - Under 26 weeks: the forecast is marked provisional.
  - A failed run keeps the previous forecasts.
- **Baselines and metrics:** naive, seasonal naive, MA(4), damped Holt-Winters (52) and Croston (α 0.1). Each run reports RMSE, MAE, WAPE and MAPE (MAPE on non-zero weeks only) on a 4-week holdout. The Forecasts page shows them.
- **Net position:** N = I − (D + SS).
  - I includes pending transfers.
  - SS combines the weekly (Q0.9 − D) gaps over the 4 weeks as √Σ. Quantiles don't add, so summing them would overstate safety stock.
- **Decision order:**
  1. Redistribution, solved as a transportation LP (`scipy.optimize.linprog`, HiGHS) that maximises Σ(m − c)·x. Only routes where margin minus transfer cost is positive are used.
  2. Markdowns.
  3. Reorders.
- **Markdown:**
  - An item is flagged when weeks of cover is above 12. Items with no forecast demand are handled separately, as idle stock.
  - Discounts from 5% to 50% are tried, using D(d) = D(1−d)^−ε. The smallest one that reaches the sell-through target is chosen. The price must stay above cost, and expected margin must not fall.
  - ε is the tenant's own price elasticity, estimated per category with a Poisson log-log model. Demand is compared against a local level taken from regular-price weeks. If prices hardly vary, a conservative category default is used.
  - `MARKDOWN_HOLDING_RATE` (default 0.15) charges a cost for stock still unsold at the end of the window. Setting it to 0 gives exactly the report's formula, Impact = Sold(d)(p(1−d)−c) − Sold(0)(p−c). With that formula alone, a markdown only pays off when ε > p/(p−c), so it almost never fires.

## Non-functional requirements

- **Tenant isolation:** every table has `tenant_id`, and every request is checked in `deps.py`.
- **Roles:** owner, manager (one store), admin (no business data).
- **Security:** passwords are stored as bcrypt hashes; SQL goes through the ORM with bound parameters; secrets live in `.env`.
- **Uploads:** chunked reading. The 100k-row test finishes in seconds, well under the 5-minute limit.
- **Background jobs:** forecasting and uploads run as background jobs with tracked status. Long lists are paginated.
