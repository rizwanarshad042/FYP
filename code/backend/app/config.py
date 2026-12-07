"""Application settings, read from environment variables / .env (NFR: secrets never in code)."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(BASE_DIR / ".env"), extra="ignore")

    # PostgreSQL in production, e.g. postgresql+psycopg://postgres:pass@localhost:5432/stocksense
    database_url: str = f"sqlite:///{(BASE_DIR / 'stocksense.db').as_posix()}"
    jwt_secret: str = "change-me-in-env"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 12
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # Forecasting / recommendation parameters (Chapter 5)
    min_history_weeks: int = 12          # below this -> moving-average fallback
    provisional_history_weeks: int = 26  # below this -> forecast marked provisional
    forecast_horizon_weeks: int = 4
    markdown_woc_threshold: float = 12.0  # weeks of cover above which an item is "slow moving"
    markdown_sell_through_target: float = 0.6
    # cost (fraction of unit cost) of a unit left unsold after the markdown window; 0 = report's base formula
    markdown_holding_rate: float = 0.15
    transfer_cost_per_unit: float = 150.0  # Rs per unit moved between branches
    upload_chunk_rows: int = 20000

    # Plans
    paid_plan_price: int = 4999  # Rs / month (simulated)


@lru_cache
def get_settings() -> Settings:
    return Settings()
