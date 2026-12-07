import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .database import init_db
from .routers import (
    admin, auth, dashboard, forecasts, inventory, notifications, pos, products, recommendations, stores,
    subscription, uploads, users,
)

logging.basicConfig(level=logging.INFO)
settings = get_settings()

app = FastAPI(title="StockSense API", version="1.0.0",
              description="Inventory intelligence for multi-branch retailers (FYP F26-131)")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_credentials=True, allow_methods=["*"], allow_headers=["*"],
)

for r in (auth, stores, users, products, inventory, pos, uploads, dashboard, forecasts, recommendations,
          subscription, admin, notifications):
    app.include_router(r.router)


@app.on_event("startup")
def _startup():
    init_db()


@app.get("/api/health")
def health():
    return {"status": "ok"}
