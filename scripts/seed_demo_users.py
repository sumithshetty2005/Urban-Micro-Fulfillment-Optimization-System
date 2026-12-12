"""Create recruiter demo accounts and seed their Navi Mumbai workspace data."""

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
from geoalchemy2 import WKTElement
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from backend.database.models import Delivery, DeliveryStatus, Transaction, User, UserRole
from backend.database.session import SessionLocal
from backend.security import hash_password
from backend.services.transactions import upsert_transactions

TENANT_ID = "mfc_navi_mumbai"
DEMO_USERS = (
    ("analyst@demo.urbanmfc.io", UserRole.PRICING_ANALYST),
    ("dispatcher@demo.urbanmfc.io", UserRole.DISPATCHER),
    ("viewer@demo.urbanmfc.io", UserRole.VIEWER),
)
DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "raw"


async def seed_demo_users() -> None:
    password = os.getenv("DEMO_USER_PASSWORD", "DemoPass123!")
    password_hash = hash_password(password)
    async with SessionLocal() as session:
        for email, role in DEMO_USERS:
            statement = (
                insert(User)
                .values(
                    email=email,
                    role=role,
                    tenant_id=TENANT_ID,
                    hashed_password=password_hash,
                    is_active=True,
                )
                .on_conflict_do_update(
                    index_elements=["email"],
                    set_={
                        "role": role,
                        "tenant_id": TENANT_ID,
                        "hashed_password": password_hash,
                        "is_active": True,
                    },
                )
            )
            await session.execute(statement)
        await session.commit()

        transaction_count = await session.scalar(
            select(func.count(Transaction.id)).where(Transaction.tenant_id == TENANT_ID)
        )
        transaction_path = DATA_DIR / "transactions.parquet"
        if not transaction_count and transaction_path.exists():
            count = await upsert_transactions(
                session, pd.read_parquet(transaction_path), tenant_id=TENANT_ID
            )
            print(f"Seeded {count} transactions for {TENANT_ID}")

        delivery_count = await session.scalar(
            select(func.count(Delivery.id)).where(Delivery.tenant_id == TENANT_ID)
        )
        delivery_path = DATA_DIR / "pending_deliveries.parquet"
        if not delivery_count and delivery_path.exists():
            frame = pd.read_parquet(delivery_path)
            rows = [
                {
                    "order_id": f"navi_{row.Order_ID}",
                    "customer_location": WKTElement(
                        f"POINT({row.Customer_Lng} {row.Customer_Lat})", srid=4326
                    ),
                    "weight_kg": float(row.Package_Weight_KG),
                    "status": DeliveryStatus.PENDING,
                    "tenant_id": TENANT_ID,
                }
                for row in frame.itertuples()
            ]
            if rows:
                statement = (
                    insert(Delivery)
                    .values(rows)
                    .on_conflict_do_nothing(index_elements=["order_id"])
                )
                await session.execute(statement)
                await session.commit()
            print(f"Seeded {len(rows)} pending deliveries for {TENANT_ID}")


def main() -> None:
    asyncio.run(seed_demo_users())
    print(f"Demo users are ready in tenant {TENANT_ID}")


if __name__ == "__main__":
    main()
