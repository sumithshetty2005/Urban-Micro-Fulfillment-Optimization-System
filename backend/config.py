from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://urban:urban@localhost:5432/urban_mfc"
    redis_url: str = "redis://localhost:6379/0"
    osrm_base_url: str = "https://router.project-osrm.org"
    google_maps_api_key: str | None = None
    max_daily_delta: float = 0.05
    min_margin: float = 0.12
    max_premium_pct: float = 0.03
    map_prices: dict[str, float] = Field(default_factory=dict)
    pricing_currency: str = Field(
        default="INR", validation_alias=AliasChoices("DEFAULT_CURRENCY", "PRICING_CURRENCY")
    )
    pricing_currency_endings: dict[str, list[float]] = {}
    jwt_secret: str = "dev-only-change-this-jwt-secret"
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 15
    refresh_token_days: int = 7
    cold_storage_dir: Path = Path("data/archive")
    s3_bucket: str | None = None
    s3_endpoint_url: str | None = None
    groq_api_key: str = ""
    groq_model: str = Field(
        default="openai/gpt-oss-120b",
        validation_alias=AliasChoices("GROQ_MODEL", "GROQ_PRIMARY_MODEL"),
    )
    groq_fallback_model: str = "qwen/qwen3.8-27b"
    otel_exporter_otlp_endpoint: str | None = None
    otel_console_export: bool = False

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
BASE_DIR = Path(__file__).resolve().parent
DATA_RAW_DIR = BASE_DIR.parent / "data" / "raw"
TRANSACTIONS_PATH = DATA_RAW_DIR / "transactions.parquet"  # legacy cold-import source only
DELIVERIES_PATH = DATA_RAW_DIR / "pending_deliveries.parquet"  # legacy cold-import source only
GROQ_API_KEY = settings.groq_api_key
