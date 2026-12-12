import asyncio
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import worker
from app.services.road_matrix import RoadMatrix
from app.worker import celery_app
from backend.database.models import Transaction, UserRole
from backend.database.session import SessionLocal, engine
from backend.main import app
from backend.security import get_current_user


@pytest.fixture(autouse=True)
def authenticated_job_client():
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=1,
        email="ci-admin@example.test",
        role=UserRole.ADMIN,
        tenant_id="default",
        is_active=True,
    )
    yield
    app.dependency_overrides.clear()


async def database_available():
    try:
        async with SessionLocal() as session:
            await session.execute(text("SELECT 1 FROM jobs LIMIT 1"))
        await engine.dispose()
        return True
    except Exception:
        await engine.dispose()
        return False


@pytest.fixture(autouse=True)
def eager_celery():
    if not asyncio.run(database_available()):
        pytest.skip("PostgreSQL/PostGIS jobs migration is unavailable")
    previous = celery_app.conf.task_always_eager
    previous_backend = celery_app.conf.result_backend
    celery_app.conf.update(
        task_always_eager=True, task_eager_propagates=False, result_backend="cache+memory://"
    )
    yield
    celery_app.conf.task_always_eager = previous
    celery_app.conf.result_backend = previous_backend


def seed_pricing_sku():
    sku = f"JOB_{uuid4().hex[:12]}"

    async def seed():
        async with SessionLocal() as session:
            now = datetime.now(UTC)
            session.add_all(
                [
                    Transaction(
                        sku_id=sku,
                        store_id="job-test",
                        timestamp=now + timedelta(minutes=i),
                        quantity=12 + i,
                        unit_price=10 + i,
                        wholesale_cost=5,
                        competitor_price=12 + i,
                        promo_flag=i % 2 == 0,
                        temperature=25,
                        rain=0,
                        weekend=i % 2,
                        festival=0,
                        holiday=0,
                        time_of_day=["Morning", "Afternoon", "Evening", "Night"][i % 4],
                    )
                    for i in range(12)
                ]
            )
            await session.commit()
        await engine.dispose()

    asyncio.run(seed())
    return sku


def test_pricing_trigger_returns_202_and_job_reaches_success():
    sku = seed_pricing_sku()
    with TestClient(app) as client:
        response = client.post(
            "/api/pricing/optimize",
            json={"sku_id": sku, "inventory": 250, "period": "Last Quarter"},
        )
        assert response.status_code == 202
        submitted = response.json()
        assert submitted["status"] == "PENDING"
        job = client.get(f"/api/jobs/{submitted['job_id']}")
        assert job.status_code == 200
        payload = job.json()
        assert payload["status"] == "SUCCESS"
        assert payload["progress"] == 100
        assert payload["result"]["sku_id"] == sku


def test_routing_solver_timeout_is_recorded_as_structured_failure(monkeypatch):
    async def seed_delivery():
        async with SessionLocal() as session:
            await session.execute(
                text(
                    "INSERT INTO deliveries (order_id, customer_location, weight_kg, status, tenant_id) VALUES (:id, ST_SetSRID(ST_MakePoint(73.03,19.04),4326)::geography, 1, 'PENDING', 'default') ON CONFLICT (order_id) DO NOTHING"
                ),
                {"id": f"JOB_{uuid4().hex}"},
            )
            await session.commit()
        await engine.dispose()

    asyncio.run(seed_delivery())

    class StubRoadMatrixClient:
        async def get_matrix(self, coordinates):
            size = len(coordinates)
            return RoadMatrix(
                [[0 if i == j else 120 for j in range(size)] for i in range(size)],
                [[0 if i == j else 1500 for j in range(size)] for i in range(size)],
                "OSRM",
            )

        async def get_route_geometry(self, coordinates):
            return [[lng, lat] for lat, lng in coordinates]

        async def aclose(self):
            return None

    monkeypatch.setattr(worker, "RoadMatrixClient", StubRoadMatrixClient)

    def timeout(*args, **kwargs):
        raise RuntimeError("OR-Tools solver time limit exceeded")

    monkeypatch.setattr(worker, "solve_routing", timeout)
    with TestClient(app) as client:
        response = client.post("/api/routing/solve", json={"num_orders": 5})
        assert response.status_code == 202
        job = client.get(f"/api/jobs/{response.json()['job_id']}").json()
        assert job["status"] == "FAILURE"
        assert job["error"]["code"] == "SOLVER_TIMEOUT"
        assert "time limit" in job["error"]["message"]
