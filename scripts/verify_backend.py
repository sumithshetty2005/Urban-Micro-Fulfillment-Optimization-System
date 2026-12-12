import asyncio
import os
import sys
import unittest

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from sqlalchemy import text

from app.worker import celery_app
from backend.database.session import SessionLocal, engine
from backend.engines.pricing import optimize_pricing
from backend.engines.routing import solve_routing
from backend.main import app


def database_is_available():
    async def check():
        try:
            async with SessionLocal() as session:
                await session.execute(text("SELECT 1"))
            await engine.dispose()
            return True
        except Exception:
            await engine.dispose()
            return False

    return asyncio.run(check())


class TestBackendEngines(unittest.TestCase):
    def setUp(self):
        self.base_dir = os.path.dirname(os.path.abspath(__file__))
        self.transactions_path = os.path.abspath(
            os.path.join(self.base_dir, "..", "data", "raw", "transactions.parquet")
        )
        self.deliveries_path = os.path.abspath(
            os.path.join(self.base_dir, "..", "data", "raw", "pending_deliveries.parquet")
        )

    def test_pricing_engine(self):
        """Test pricing OLS regression and optimization loop."""
        print("\n--- Testing Pricing Engine ---")
        sku = "SKU_001"
        res = optimize_pricing(self.transactions_path, sku)

        self.assertEqual(res["sku_id"], sku)
        self.assertIn("elasticity", res)
        self.assertIn("r_squared", res)
        self.assertIn("coefs", res)
        self.assertIn("metrics", res)
        self.assertIn("curve", res)

        elasticity = res["elasticity"]
        print(f"SKU_001 Elasticity Coefficient (Beta_1): {elasticity}")
        self.assertTrue(elasticity < 0, f"Elasticity should be negative, got {elasticity}")

        metrics = res["metrics"]
        curr_p = metrics["current_price"]
        opt_p = metrics["optimal_price"]
        print(f"Current Price: {curr_p}, Optimal Price: {opt_p}")
        self.assertTrue(curr_p * 0.95 - 0.01 <= opt_p <= curr_p * 1.05 + 0.01)
        self.assertIn(
            res["guardrail_audit"]["binding_constraint"],
            {"DAILY_DELTA_CAP", "MAP_FLOOR", "COMPETITOR_CEILING", "UNCONSTRAINED"},
        )
        self.assertIn("first_stage_f_stat", res)

        curve = res["curve"]
        self.assertTrue(len(curve) > 0)
        self.assertGreaterEqual(curve[0]["price"], res["guardrail_audit"]["feasible_min"])
        print("Pricing Engine verified successfully!")

    def test_routing_engine(self):
        """Test OR-Tools CVRP solver and Haversine matrix calculations."""
        print("\n--- Testing Routing Engine ---")
        res = solve_routing(self.deliveries_path)

        self.assertIn("routes", res)
        self.assertIn("metrics", res)

        metrics = res["metrics"]
        print(f"Total distance: {metrics['total_distance_km']} km")
        print(f"Total package weight: {metrics['total_weight_kg']} KG")
        self.assertTrue(metrics["num_drivers"] >= 4)

        routes = res["routes"]
        all_serviced_nodes = set()

        for driver, data in routes.items():
            stops = data["stops"]
            total_wt = data["total_weight_kg"]
            dist = data["total_distance_km"]
            print(
                f"Driver '{driver}' => Weight: {total_wt} KG / 15.0 KG max, Stops count: {len(stops)}, Distance: {dist} km"
            )

            self.assertTrue(total_wt <= 15.0, f"{driver} weight {total_wt} exceeded 15.0 KG!")

            self.assertEqual(stops[0]["node_index"], 0)
            self.assertEqual(stops[-1]["node_index"], 0)

            for stop in stops[1:-1]:
                all_serviced_nodes.add(stop["node_index"])

        print(f"Total unique orders serviced in CVRP: {len(all_serviced_nodes)}/25")
        self.assertEqual(len(all_serviced_nodes), 25)
        print("Routing Engine verified successfully!")


class TestFastAPIEndpoints(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not database_is_available():
            raise unittest.SkipTest(
                "PostgreSQL is unavailable; start docker compose and apply migrations"
            )

    def setUp(self):
        self.client = TestClient(app)
        self.client.__enter__()
        self.previous_eager = celery_app.conf.task_always_eager
        self.previous_backend = celery_app.conf.result_backend
        celery_app.conf.update(
            task_always_eager=True, task_eager_propagates=False, result_backend="cache+memory://"
        )

    def tearDown(self):
        self.client.__exit__(None, None, None)
        celery_app.conf.task_always_eager = self.previous_eager
        celery_app.conf.result_backend = self.previous_backend

    def test_api_skus(self):
        """Test GET /api/skus."""
        print("\n--- Testing GET /api/skus ---")
        response = self.client.get("/api/skus")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("skus", data)
        self.assertTrue(len(data["skus"]) > 0)
        print(f"SKUs endpoint returned: {data['skus']}")

    def test_api_pricing(self):
        """Test GET /api/pricing."""
        print("\n--- Testing GET /api/pricing ---")

        async def has_sku():
            async with SessionLocal() as session:
                count = await session.scalar(
                    text("SELECT count(*) FROM transactions WHERE sku_id='SKU_001'")
                )
            await engine.dispose()
            return count

        if not asyncio.run(has_sku()):
            self.skipTest("SKU_001 is not seeded in PostgreSQL")
        response = self.client.post("/api/pricing/optimize", json={"sku_id": "SKU_001"})
        self.assertEqual(response.status_code, 202)
        data = self.client.get(f"/api/jobs/{response.json()['job_id']}").json()
        self.assertEqual(data["status"], "SUCCESS")
        self.assertEqual(data["result"]["sku_id"], "SKU_001")
        print("Pricing job API verified successfully!")

    def test_api_routing(self):
        """Test GET /api/routing."""
        print("\n--- Testing GET /api/routing ---")

        async def has_delivery():
            async with SessionLocal() as session:
                count = await session.scalar(
                    text("SELECT count(*) FROM deliveries WHERE status='PENDING'")
                )
            await engine.dispose()
            return count

        if not asyncio.run(has_delivery()):
            self.skipTest("No pending deliveries are seeded in PostgreSQL")
        response = self.client.post("/api/routing/solve", json={"num_orders": 25})
        self.assertEqual(response.status_code, 202)
        data = self.client.get(f"/api/jobs/{response.json()['job_id']}").json()
        self.assertEqual(data["status"], "SUCCESS")
        self.assertIn("routes", data["result"])
        print("Routing job API verified successfully!")


def np_round(val, decimals):
    import numpy as np

    return float(np.round(val, decimals))


if __name__ == "__main__":
    unittest.main()
