import re
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
from sqlalchemy.dialects.postgresql import insert

from backend.config import settings
from backend.database.models import Transaction

ALIASES = {
    "Timestamp": "timestamp",
    "SKU_ID": "sku_id",
    "Store_ID": "store_id",
    "Price": "unit_price",
    "Wholesale_Cost": "wholesale_cost",
    "Competitor_Price": "competitor_price",
    "Promotion_Active": "promo_flag",
    "Quantity_Sold": "quantity",
    "Temperature": "temperature",
    "Rain": "rain",
    "Weekend": "weekend",
    "Festival": "festival",
    "Holiday": "holiday",
    "Time_of_Day": "time_of_day",
}
REQUIRED = {"timestamp", "sku_id", "quantity", "unit_price", "competitor_price"}
UPSERT_KEY = ["tenant_id", "sku_id", "store_id", "timestamp"]


def normalize_transactions(frame: pd.DataFrame, tenant_id: str = "default") -> pd.DataFrame:
    frame = frame.rename(columns=ALIASES).copy()
    missing = REQUIRED - set(frame.columns)
    if missing:
        raise ValueError(f"Missing required transaction columns: {', '.join(sorted(missing))}")
    defaults = {
        "store_id": "default",
        "wholesale_cost": 0.0,
        "promo_flag": False,
        "temperature": 0.0,
        "rain": 0,
        "weekend": 0,
        "festival": 0,
        "holiday": 0,
        "time_of_day": "Morning",
    }
    for key, value in defaults.items():
        if key not in frame:
            frame[key] = value
    # Tenant ownership comes from the authenticated principal, never from uploaded content.
    frame["tenant_id"] = tenant_id
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True, errors="coerce")
    if frame["timestamp"].isna().any():
        raise ValueError("timestamp contains invalid values")
    for key in ("quantity", "unit_price", "competitor_price", "wholesale_cost"):
        frame[key] = pd.to_numeric(frame[key], errors="coerce")
    if frame[["quantity", "unit_price", "competitor_price", "wholesale_cost"]].isna().any().any():
        raise ValueError("quantity and price fields must be numeric")
    if (frame[["unit_price", "competitor_price"]] <= 0).any().any() or (
        frame["quantity"] < 0
    ).any():
        raise ValueError("prices must be positive and quantity cannot be negative")
    frame["promo_flag"] = frame["promo_flag"].astype(bool)
    return frame[[c.name for c in Transaction.__table__.columns if c.name != "id"]]


async def upsert_transactions(session, frame: pd.DataFrame, tenant_id: str = "default") -> int:
    rows = normalize_transactions(frame, tenant_id=tenant_id).to_dict(orient="records")
    if not rows:
        return 0
    stmt = insert(Transaction).values(rows)
    updates = {col: getattr(stmt.excluded, col) for col in rows[0] if col not in UPSERT_KEY}
    stmt = stmt.on_conflict_do_update(index_elements=UPSERT_KEY, set_=updates)
    await session.execute(stmt)
    await session.commit()
    return len(rows)


def write_cold_archive(frame: pd.DataFrame, filename: str) -> Path:
    safe_name = re.sub(r"[^A-Za-z0-9_.-]", "_", Path(filename).stem) or "transactions"
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S_%fZ")
    if settings.s3_bucket:
        import io

        import boto3

        buffer = io.BytesIO()
        frame.to_parquet(buffer, index=False)
        key = f"transactions/{stamp}_{safe_name}.parquet"
        boto3.client("s3", endpoint_url=settings.s3_endpoint_url).put_object(
            Bucket=settings.s3_bucket, Key=key, Body=buffer.getvalue()
        )
        return Path(f"s3://{settings.s3_bucket}/{key}")
    target_dir = settings.cold_storage_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"{stamp}_{safe_name}.parquet"
    frame.to_parquet(path, index=False)
    return path
