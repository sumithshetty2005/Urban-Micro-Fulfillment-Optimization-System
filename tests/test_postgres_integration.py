"""PostGIS integration checks. Run with `docker compose up -d db && alembic upgrade head && pytest -q`."""

import asyncio
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from backend.database.models import Delivery, Transaction, UserRole
from backend.database.session import SessionLocal, engine
from backend.main import app
from backend.security import get_current_user


@pytest.fixture(autouse=True)
def authenticated_integration_client():
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=1,
        email="ci-admin@example.test",
        role=UserRole.ADMIN,
        tenant_id="default",
        is_active=True,
    )
    yield
    app.dependency_overrides.clear()


async def postgres_ready():
    try:
        async with SessionLocal() as session:
            await session.execute(text("SELECT 1"))
        await engine.dispose()
        return True
    except Exception:
        await engine.dispose()
        return False


@pytest.fixture(scope="module", autouse=True)
def require_postgres():
    if not asyncio.run(postgres_ready()):
        pytest.skip("PostgreSQL/PostGIS is not running; start docker compose and apply migrations")


def test_concurrent_upload_is_idempotent():
    sku = f"TEST_{uuid.uuid4().hex}"
    stamp = datetime.now(UTC).isoformat()
    csv = (
        "Timestamp,SKU_ID,Store_ID,Price,Competitor_Price,Quantity_Sold\n"
        f"{stamp},{sku},integration,12.5,13.0,2\n"
    ).encode()

    with TestClient(app) as client:

        def upload(_):
            return client.post(
                "/api/upload_transactions", files={"file": ("test.csv", BytesIO(csv), "text/csv")}
            )

        with ThreadPoolExecutor(max_workers=8) as executor:
            responses = list(executor.map(upload, range(8)))
    assert all(response.status_code == 200 for response in responses), [r.text for r in responses]

    async def count_rows():
        await engine.dispose()
        try:
            async with SessionLocal() as session:
                return await session.scalar(
                    select(func.count()).select_from(Transaction).where(Transaction.sku_id == sku)
                )
        finally:
            await engine.dispose()

    assert asyncio.run(count_rows()) == 1


def test_delivery_spatial_query_uses_postgis():
    order = f"SPATIAL_{uuid.uuid4().hex}"

    async def query():
        await engine.dispose()
        try:
            async with SessionLocal() as session:
                await session.execute(
                    text(
                        "INSERT INTO deliveries (order_id, customer_location, weight_kg, status, tenant_id) VALUES (:id, ST_SetSRID(ST_MakePoint(73.0297, 19.0330),4326)::geography, 1, 'PENDING', 'default')"
                    ),
                    {"id": order},
                )
                await session.commit()
                return await session.scalar(
                    select(func.count())
                    .select_from(Delivery)
                    .where(
                        Delivery.order_id == order,
                        func.ST_DWithin(
                            Delivery.customer_location,
                            func.ST_SetSRID(func.ST_MakePoint(73.0297, 19.0330), 4326).cast(
                                Delivery.customer_location.type
                            ),
                            1000,
                        ),
                    )
                )
        finally:
            await engine.dispose()

    assert asyncio.run(query()) == 1
