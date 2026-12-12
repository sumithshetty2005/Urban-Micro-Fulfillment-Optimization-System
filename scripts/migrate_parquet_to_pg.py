"""One-time importer for legacy transaction and pending-delivery Parquet files."""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
from geoalchemy2 import WKTElement
from sqlalchemy.dialects.postgresql import insert

from backend.database.models import Delivery, DeliveryStatus
from backend.database.session import SessionLocal
from backend.services.transactions import upsert_transactions


async def migrate(transactions: Path | None, deliveries: Path | None, tenant_id: str = "default"):
    async with SessionLocal() as session:
        if transactions and transactions.exists():
            frame = pd.read_parquet(transactions)
            frame["tenant_id"] = tenant_id
            count = await upsert_transactions(session, frame, tenant_id=tenant_id)
            print(f"Imported/upserted {count} transactions from {transactions}")
        if deliveries and deliveries.exists():
            frame = pd.read_parquet(deliveries)
            rows = [
                {
                    "order_id": str(r.Order_ID),
                    "customer_location": WKTElement(
                        f"POINT({r.Customer_Lng} {r.Customer_Lat})", srid=4326
                    ),
                    "weight_kg": float(r.Package_Weight_KG),
                    "status": DeliveryStatus.PENDING,
                }
                for r in frame.itertuples()
            ]
            if rows:
                stmt = insert(Delivery).values(rows)
                stmt = stmt.on_conflict_do_update(
                    index_elements=["order_id"],
                    set_={
                        "customer_location": stmt.excluded.customer_location,
                        "weight_kg": stmt.excluded.weight_kg,
                    },
                )
                await session.execute(stmt)
                await session.commit()
            print(f"Imported {len(rows)} deliveries from {deliveries}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--transactions", type=Path, default=Path("data/raw/transactions.parquet"))
    parser.add_argument(
        "--deliveries", type=Path, default=Path("data/raw/pending_deliveries.parquet")
    )
    parser.add_argument("--tenant-id", default="default")
    args = parser.parse_args()
    asyncio.run(migrate(args.transactions, args.deliveries, args.tenant_id))
