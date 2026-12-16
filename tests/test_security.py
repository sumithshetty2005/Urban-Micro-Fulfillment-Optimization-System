import json
import logging
import sys
from types import SimpleNamespace
from uuid import uuid4
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from limits.storage import MemoryStorage
from limits.strategies import FixedWindowRateLimiter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.database.models import UserRole
from backend import main as backend_main
from backend.main import app
from backend.routers import auth as auth_router
from backend.security import get_current_user, limiter
from backend.security import decode_token
from backend.services.upload_security import (
    sanitize_formula_injection,
    validate_upload_payload,
)


@pytest.fixture
def client():
    old_storage, old_strategy = limiter._storage, limiter._limiter
    limiter._storage = MemoryStorage()
    limiter._limiter = FixedWindowRateLimiter(limiter._storage)
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    limiter._storage, limiter._limiter = old_storage, old_strategy


def principal(role=UserRole.VIEWER):
    return SimpleNamespace(
        id=1, email="analyst@example.test", role=role, tenant_id="tenant-a", is_active=True
    )


def test_protected_read_requires_authentication(client):
    response = client.get("/api/skus")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_job_status_allows_120_polls_per_minute(client, monkeypatch):
    job_id = uuid4()
    job = SimpleNamespace(
        id=str(job_id),
        status="PENDING",
        progress=0,
        stage="Queued",
        job_metadata={},
        result=None,
        error=None,
        created_at=None,
        updated_at=None,
    )

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def scalar(self, _query):
            return job

    monkeypatch.setattr(backend_main, "SessionLocal", FakeSession)
    app.dependency_overrides[get_current_user] = lambda: principal(UserRole.ADMIN)
    path = f"/api/jobs/{job_id}"

    for _ in range(120):
        response = client.get(path)
        assert response.status_code == 200

    assert client.get(path).status_code == 429


def test_pricing_strategy_accepts_question_and_model_context(client, monkeypatch):
    received = {}

    def fake_explain_pricing(**kwargs):
        received.update(kwargs)
        return "Grounded pricing recommendation."

    monkeypatch.setattr(backend_main, "explain_pricing", fake_explain_pricing)
    app.dependency_overrides[get_current_user] = lambda: principal(UserRole.VIEWER)
    payload = {
        "sku_id": "SKU_001",
        "price": 18,
        "comp_price": 17,
        "promo": 1,
        "temp": 28,
        "rain": 0,
        "weekend": 1,
        "festival": 0,
        "holiday": 0,
        "tod": "Evening",
        "predicted_demand": 80,
        "predicted_revenue": 1440,
        "predicted_profit": 520,
        "elasticity": -1.2,
        "unit_cost": 11,
        "inventory": 100,
        "user_question": "What if inventory drops to 80 units?",
        "sku_metrics": {"current_price": 18},
        "ols_coefficients": {"beta_1": -1.2},
        "guardrail_status": {"guardrail_warning": "Margin floor applies"},
        "xai_contributions": {"My Price Impact": 2.5},
    }

    response = client.post("/api/pricing/strategy", json=payload)

    assert response.status_code == 200
    assert response.json()["explanation"] == "Grounded pricing recommendation."
    assert received["user_question"] == payload["user_question"]
    assert received["simulation_context"]["ols_coefficients"] == payload["ols_coefficients"]
    assert received["simulation_context"]["xai_contributions"] == payload["xai_contributions"]


def test_login_returns_jwt_with_rate_limiting_enabled(client, monkeypatch):
    user = SimpleNamespace(
        id=7,
        email="admin@example.test",
        role=UserRole.ADMIN,
        tenant_id="tenant-a",
        is_active=True,
        hashed_password="test-hash",
    )

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def scalar(self, _query):
            return user

    monkeypatch.setattr(auth_router, "SessionLocal", FakeSession)
    monkeypatch.setattr(auth_router, "verify_password", lambda _password, _hashed: True)
    response = client.post(
        "/api/auth/login",
        data={"username": user.email, "password": "correct horse battery staple"},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["token_type"] == "bearer"
    assert decode_token(payload["access_token"], "access")["sub"] == str(user.id)


def test_register_creates_user_and_returns_login_token_payload(client, monkeypatch):
    class FakeSession:
        user = None

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def scalar(self, _query):
            return None

        def add(self, user):
            self.user = user

        async def commit(self):
            self.user.id = 44

        async def refresh(self, _user):
            return None

    monkeypatch.setattr(auth_router, "SessionLocal", FakeSession)
    monkeypatch.setattr(auth_router, "hash_password", lambda password: f"hashed:{password}")
    response = client.post(
        "/api/auth/register",
        json={
            "email": "  Analyst@Example.Test ",
            "password": "strong-password",
            "role": "PRICING_ANALYST",
        },
    )

    assert response.status_code == 201, response.text
    payload = response.json()
    assert set(payload) == {"access_token", "refresh_token", "token_type", "user"}
    assert payload["user"] == {
        "id": 44,
        "email": "analyst@example.test",
        "role": "PRICING_ANALYST",
        "tenant_id": "mfc_navi_mumbai",
    }
    assert decode_token(payload["access_token"], "access")["sub"] == "44"


def test_register_rejects_duplicate_email_with_409(client, monkeypatch):
    class DuplicateSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def scalar(self, _query):
            return 12

    monkeypatch.setattr(auth_router, "SessionLocal", DuplicateSession)
    response = client.post(
        "/api/auth/register",
        json={"email": "existing@example.test", "password": "strong-password"},
    )
    assert response.status_code == 409


def test_register_rejects_admin_self_escalation_with_403(client):
    response = client.post(
        "/api/auth/register",
        json={"email": "new@example.test", "password": "strong-password", "role": "ADMIN"},
    )
    assert response.status_code == 403


def test_wrong_role_is_forbidden_before_database_access(client):
    app.dependency_overrides[get_current_user] = lambda: principal(UserRole.VIEWER)
    response = client.post("/api/pricing/retrain", json={"period": "Last Quarter"})
    assert response.status_code == 403


@pytest.mark.parametrize(
    ("path", "payload", "role"),
    [
        ("/api/pricing/optimize", {"sku_id": "SKU_001"}, UserRole.DISPATCHER),
        ("/api/pricing/optimize", {"sku_id": "SKU_001"}, UserRole.VIEWER),
        ("/api/pricing/retrain", {}, UserRole.DISPATCHER),
        ("/api/pricing/retrain", {}, UserRole.VIEWER),
        ("/api/routing/solve", {}, UserRole.PRICING_ANALYST),
        ("/api/routing/solve", {}, UserRole.VIEWER),
    ],
)
def test_solve_endpoints_reject_roles_without_write_access(client, path, payload, role):
    app.dependency_overrides[get_current_user] = lambda: principal(role)

    response = client.post(path, json=payload)

    assert response.status_code == 403


def test_upload_rejects_oversize_and_malicious_file(client):
    app.dependency_overrides[get_current_user] = lambda: principal(UserRole.PRICING_ANALYST)
    too_large = client.post(
        "/api/upload_transactions",
        files={"file": ("data.csv", b"a,b\n" + b"x" * (10 * 1024 * 1024), "text/csv")},
    )
    assert too_large.status_code == 413
    malicious = client.post(
        "/api/upload_transactions", files={"file": ("payload.csv", b"\x00\x00\x00\x00", "text/csv")}
    )
    assert malicious.status_code == 400


def test_csv_validation_and_formula_injection_sanitization():
    assert validate_upload_payload("sales.csv", "text/csv", b"sku,price\nA,2.99\n") == "csv"
    with pytest.raises(ValueError):
        validate_upload_payload("fake.parquet", "application/octet-stream", b"not parquet")
    frame = sanitize_formula_injection(
        __import__("pandas").DataFrame({"name": ["=1+1", " safe", "@SUM(A1)"]})
    )
    assert frame["name"].tolist() == ["'=1+1", " safe", "'@SUM(A1)"]


def test_rate_limit_returns_429_and_retry_after(client):
    # The refresh endpoint rejects malformed tokens without touching PostgreSQL.
    responses = [
        client.post("/api/auth/refresh", json={"refresh_token": "invalid"}) for _ in range(11)
    ]
    limited = responses[-1]
    assert limited.status_code == 429
    assert "retry-after" in limited.headers


def test_prometheus_metrics_endpoint_is_available(client, monkeypatch):
    class MetricsRedis:
        def zremrangebyscore(self, *_args):
            return 0

        def mget(self, *_keys):
            return ["2.5", "1", "12.0", "0.2"]

        def get(self, key):
            return "1" if ":solver_bucket:" in key else None

        def zcard(self, *_args):
            return 3

    monkeypatch.setattr("backend.observability._REDIS", MetricsRedis())
    response = client.get("/metrics")
    assert response.status_code == 200
    for metric_name in (
        "http_request_duration_seconds",
        "solver_duration_seconds_bucket",
        "active_celery_jobs",
        "pricing_elasticity_f_stat",
        "prediction_mape_drift",
    ):
        assert metric_name in response.text


def test_request_log_is_single_line_json_with_correlation_fields(client, caplog):
    job_id = str(uuid4())
    response = client.get(f"/api/jobs/{job_id}", headers={"X-Request-ID": "test-request-123"})
    assert response.status_code == 401
    event = next(
        record
        for record in caplog.records
        if record.name == "http"
        and isinstance(record.msg, dict)
        and record.msg.get("event") == "request_complete"
    )
    formatter = next(
        handler.formatter
        for handler in logging.getLogger().handlers
        if handler.formatter and type(handler.formatter).__name__ == "ProcessorFormatter"
    )
    serialized = formatter.format(event)
    assert "\n" not in serialized
    record = json.loads(serialized)
    assert record["timestamp"]
    assert record["level"] == "info"
    assert record["request_id"] == "test-request-123"
    assert record["tenant_id"] is None
    assert record["job_id"] == job_id
    assert response.headers["x-request-id"] == "test-request-123"
