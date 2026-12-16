import asyncio
import json
import os
import sys
from typing import Literal
from uuid import UUID, uuid4

import pandas as pd
from fastapi import (
    Body,
    Depends,
    FastAPI,
    File,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import jwt
from prometheus_fastapi_instrumentator import Instrumentator
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from sqlalchemy import func, select

from app.worker import (
    optimize_pricing_task,
    retrain_pricing_task,
    solve_routing_task,
    worker_engine,
)
from backend.database.models import (
    Delivery,
    JobRecord,
    PricingRun,
    RoutingRun,
    Transaction,
    User,
    UserRole,
)
from backend.database.session import SessionLocal, engine
from backend.observability import (
    CorrelationIdMiddleware,
    configure_logging,
    configure_tracing,
    register_metrics_collector,
)
from backend.security import (
    create_token_pair,
    decode_token,
    get_current_user,
    limiter,
    require_roles,
)
from backend.routers.auth import router as auth_router
from backend.services.explainability import explain_pricing
from backend.services.transactions import (
    normalize_transactions,
    upsert_transactions,
    write_cold_archive,
)
from backend.services.upload_security import (
    sanitize_formula_injection,
    validate_upload_payload,
)

configure_logging()

app = FastAPI(
    title="Urban Micro-Fulfillment Optimization API",
    description="High-performance backend serving econometric pricing regression and CVRP route optimization engines.",
    version="1.0.0",
)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(CorrelationIdMiddleware)
app.include_router(auth_router)


class RefreshRequest(BaseModel):
    refresh_token: str


@app.post("/api/auth/refresh")
@limiter.limit("10/minute")
async def refresh_access_token(request: Request, response: Response, body: RefreshRequest):
    try:
        claims = decode_token(body.refresh_token, "refresh")
        user_id = int(claims["sub"])
    except (jwt.PyJWTError, KeyError, TypeError, ValueError):
        raise HTTPException(
            status_code=401, detail="Invalid refresh token", headers={"WWW-Authenticate": "Bearer"}
        )
    async with SessionLocal() as session:
        user = await session.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=401, detail="Invalid refresh token", headers={"WWW-Authenticate": "Bearer"}
        )
    return create_token_pair(user)


@app.get("/api/auth/me")
@limiter.limit("60/minute")
async def auth_me(request: Request, response: Response, user: User = Depends(get_current_user)):
    return {
        "id": user.id,
        "email": user.email,
        "role": user.role.value,
        "tenant_id": user.tenant_id,
        "is_active": user.is_active,
    }


@app.get("/api/skus")
@limiter.limit("60/minute")
async def get_skus(request: Request, response: Response, user: User = Depends(get_current_user)):
    """
    Fetch the list of unique SKUs available in transactions.parquet
    """
    try:
        async with SessionLocal() as session:
            result = await session.scalars(
                select(Transaction.sku_id)
                .where(Transaction.tenant_id == user.tenant_id)
                .distinct()
                .order_by(Transaction.sku_id)
            )
            return {"skus": list(result.all())}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error reading SKUs: {e!s}")


@app.get("/api/pricing/latest/{sku_id}")
@limiter.limit("60/minute")
async def get_latest_pricing_snapshot(
    request: Request, response: Response, sku_id: str, user: User = Depends(get_current_user)
):
    async with SessionLocal() as session:
        snapshot = await session.scalar(
            select(PricingRun)
            .where(PricingRun.tenant_id == user.tenant_id, PricingRun.sku_id == sku_id)
            .order_by(PricingRun.created_at.desc())
            .limit(1)
        )
    if snapshot is None:
        raise HTTPException(status_code=404, detail="No pricing optimization snapshot is available")
    return {
        **(snapshot.output or {}),
        "snapshot_created_at": snapshot.created_at,
        "snapshot_parameters": snapshot.parameters,
    }


@app.get("/api/routing/latest")
@limiter.limit("60/minute")
async def get_latest_routing_snapshot(
    request: Request, response: Response, user: User = Depends(get_current_user)
):
    async with SessionLocal() as session:
        snapshot = await session.scalar(
            select(RoutingRun)
            .where(RoutingRun.tenant_id == user.tenant_id)
            .order_by(RoutingRun.created_at.desc())
            .limit(1)
        )
    if snapshot is None:
        raise HTTPException(status_code=404, detail="No routing allocation snapshot is available")
    return {
        **(snapshot.output or {}),
        "snapshot_created_at": snapshot.created_at,
        "snapshot_parameters": snapshot.parameters,
    }


class PricingJobRequest(BaseModel):
    sku_id: str = Field(min_length=1, max_length=100)
    inventory: int = Field(default=250, gt=0, le=1_000_000)
    period: Literal["Last 7 Days", "Last 30 Days", "Last Quarter"] = "Last Quarter"


class RoutingJobRequest(BaseModel):
    num_drivers: int = Field(default=7, ge=1, le=500)
    capacity_limit_kg: float = Field(default=15, gt=0, le=10000)
    num_orders: int = Field(default=25, ge=5, le=10000)
    fuel_price: float = Field(default=104, gt=0)
    mileage: float = Field(default=35, gt=0)
    max_delivery_time: int = Field(default=45, gt=0)
    optimization_goal: Literal[
        "Lowest Total Cost", "Lowest Fuel Cost", "Fastest Delivery", "Balanced Workload"
    ] = "Lowest Total Cost"
    enable_priority: bool = False
    driver_mode: Literal["Manual", "AI Recommended"] = "Manual"


class RetrainJobRequest(BaseModel):
    period: Literal["Last 7 Days", "Last 30 Days", "Last Quarter"] = "Last Quarter"


class PricingStrategyRequest(BaseModel):
    sku_id: str = Field(min_length=1, max_length=100)
    price: float = Field(gt=0)
    comp_price: float = Field(gt=0)
    promo: Literal[0, 1]
    temp: float
    rain: Literal[0, 1]
    weekend: Literal[0, 1]
    festival: Literal[0, 1]
    holiday: Literal[0, 1]
    tod: Literal["Morning", "Afternoon", "Evening", "Night"]
    predicted_demand: float = Field(ge=0)
    predicted_revenue: float = Field(ge=0)
    predicted_profit: float
    elasticity: float
    unit_cost: float = Field(ge=0)
    inventory: int = Field(gt=0, le=1_000_000)
    user_question: str | None = Field(default=None, max_length=1200)
    sku_metrics: dict[str, float | int | str | bool | None] = Field(default_factory=dict)
    ols_coefficients: dict[str, float] = Field(default_factory=dict)
    guardrail_status: dict[str, float | int | str | bool | None] = Field(default_factory=dict)
    xai_contributions: dict[str, float] = Field(default_factory=dict)


async def enqueue_job(task, task_name: str, payload: dict, tenant_id: str):
    job_id = str(uuid4())
    payload = {**payload, "tenant_id": tenant_id}
    async with SessionLocal() as session:
        session.add(
            JobRecord(
                id=job_id,
                task_name=task_name,
                status="PENDING",
                progress=0,
                stage="Queued",
                request_payload=payload,
                tenant_id=tenant_id,
            )
        )
        await session.commit()
    try:
        await asyncio.to_thread(task.apply_async, args=[job_id, payload], task_id=job_id)
    except Exception as exc:
        async with SessionLocal() as session:
            job = await session.get(JobRecord, job_id)
            job.status, job.stage, job.progress = "FAILURE", "Queue unavailable", 100
            job.error = {"code": "BROKER_UNAVAILABLE", "message": str(exc)}
            await session.commit()
        raise HTTPException(status_code=503, detail="Background job queue is unavailable")
    return {"job_id": job_id, "status": "PENDING"}


@app.post("/api/pricing/optimize", status_code=202)
@limiter.limit("5/minute")
async def trigger_pricing(
    request: Request,
    response: Response,
    body: PricingJobRequest,
    user: User = Depends(require_roles(UserRole.ADMIN, UserRole.PRICING_ANALYST)),
):
    async with SessionLocal() as session:
        exists = await session.scalar(
            select(func.count())
            .select_from(Transaction)
            .where(Transaction.sku_id == body.sku_id, Transaction.tenant_id == user.tenant_id)
        )
    if not exists:
        raise HTTPException(status_code=404, detail=f"No transaction data for SKU {body.sku_id}")
    return await enqueue_job(optimize_pricing_task, "pricing", body.model_dump(), user.tenant_id)


@app.post("/api/routing/solve", status_code=202)
@limiter.limit("5/minute")
async def trigger_routing(
    request: Request,
    response: Response,
    body: RoutingJobRequest,
    user: User = Depends(require_roles(UserRole.ADMIN, UserRole.DISPATCHER)),
):
    async with SessionLocal() as session:
        exists = await session.scalar(
            select(func.count())
            .select_from(Delivery)
            .where(Delivery.status == "PENDING", Delivery.tenant_id == user.tenant_id)
        )
    if not exists:
        raise HTTPException(status_code=404, detail="No pending deliveries found")
    return await enqueue_job(solve_routing_task, "routing", body.model_dump(), user.tenant_id)


@app.post("/api/pricing/retrain", status_code=202)
@limiter.limit("5/minute")
async def trigger_retrain(
    request: Request,
    response: Response,
    body: RetrainJobRequest = Body(default=RetrainJobRequest()),
    user: User = Depends(require_roles(UserRole.ADMIN, UserRole.PRICING_ANALYST)),
):
    return await enqueue_job(retrain_pricing_task, "retrain", body.model_dump(), user.tenant_id)


@app.get("/api/jobs/{job_id}")
@limiter.limit("120/minute")
async def get_job(
    request: Request, response: Response, job_id: UUID, user: User = Depends(get_current_user)
):
    async with SessionLocal() as session:
        job = await session.scalar(
            select(JobRecord).where(
                JobRecord.id == str(job_id), JobRecord.tenant_id == user.tenant_id
            )
        )
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return {
        "job_id": job.id,
        "status": job.status,
        "progress": job.progress,
        "stage": job.stage,
        "metadata": job.job_metadata,
        "result": job.result,
        "error": job.error,
        "created_at": job.created_at,
        "updated_at": job.updated_at,
    }


@app.get("/api/jobs/{job_id}/stream")
@limiter.limit("30/minute")
async def stream_job(
    request: Request, response: Response, job_id: UUID, user: User = Depends(get_current_user)
):
    async def events():
        terminal = {"SUCCESS", "FAILURE", "REVOKED"}
        while True:
            async with SessionLocal() as session:
                job = await session.scalar(
                    select(JobRecord).where(
                        JobRecord.id == str(job_id), JobRecord.tenant_id == user.tenant_id
                    )
                )
            if job is None:
                yield 'event: error\ndata: {"message":"Job not found"}\n\n'
                break
            payload = {
                "job_id": job.id,
                "status": job.status,
                "progress": job.progress,
                "stage": job.stage,
                "metadata": job.job_metadata,
                "result": job.result,
                "error": job.error,
            }
            yield f"event: status\ndata: {json.dumps(payload, default=str)}\n\n"
            if job.status in terminal:
                break
            await asyncio.sleep(1)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/pricing/explain")
@limiter.limit("5/minute")
def explain_pricing_with_llm(
    request: Request,
    response: Response,
    sku_id: str,
    price: float,
    comp_price: float,
    promo: int,
    temp: float,
    rain: int,
    weekend: int,
    festival: int,
    holiday: int,
    tod: str,
    predicted_demand: float,
    predicted_revenue: float,
    predicted_profit: float,
    elasticity: float,
    unit_cost: float,
    inventory: int,
    user: User = Depends(get_current_user),
):
    """
    Delegates to explain_pricing service to analyze parameters and return LLM insight.
    """
    explanation = explain_pricing(
        sku_id=sku_id,
        price=price,
        comp_price=comp_price,
        promo=promo,
        temp=temp,
        rain=rain,
        weekend=weekend,
        festival=festival,
        holiday=holiday,
        tod=tod,
        predicted_demand=predicted_demand,
        predicted_revenue=predicted_revenue,
        predicted_profit=predicted_profit,
        elasticity=elasticity,
        unit_cost=unit_cost,
        inventory=inventory,
    )
    return {"explanation": explanation}


@app.post("/api/pricing/strategy")
@limiter.limit("5/minute")
def create_pricing_strategy(
    request: Request,
    response: Response,
    body: PricingStrategyRequest,
    user: User = Depends(get_current_user),
):
    explanation = explain_pricing(
        **body.model_dump(
            exclude={
                "user_question",
                "sku_metrics",
                "ols_coefficients",
                "guardrail_status",
                "xai_contributions",
            }
        ),
        user_question=body.user_question,
        simulation_context={
            "sku_metrics": body.sku_metrics,
            "ols_coefficients": body.ols_coefficients,
            "guardrail_status": body.guardrail_status,
            "xai_contributions": body.xai_contributions,
        },
    )
    return {"explanation": explanation}


@app.post("/api/transactions/upload")
@app.post("/api/upload_transactions")
@limiter.limit("60/minute")
async def upload_transactions_log(
    request: Request,
    response: Response,
    file: UploadFile = File(...),
    user: User = Depends(require_roles(UserRole.ADMIN, UserRole.PRICING_ANALYST)),
):
    """
    Accepts daily transaction log CSV or Parquet files and updates the database repository (transactions.parquet).
    """
    try:
        filename = file.filename or ""
        payload = await file.read(10 * 1024 * 1024 + 1)
        kind = validate_upload_payload(filename, file.content_type, payload)
        stream = __import__("io").BytesIO(payload)
        df = pd.read_csv(stream) if kind == "csv" else pd.read_parquet(stream)
        df = sanitize_formula_injection(df)
        normalized = normalize_transactions(df, tenant_id=user.tenant_id)
        async with SessionLocal() as session:
            count = await upsert_transactions(session, normalized, tenant_id=user.tenant_id)
        archive = write_cold_archive(df, filename)
        return {"status": "success", "rows_ingested": count, "archive": str(archive)}
    except ValueError as e:
        code = 413 if "10 MB" in str(e) else 400
        raise HTTPException(status_code=code, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error parsing transaction log: {e!s}")


register_metrics_collector()
Instrumentator().instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)
configure_tracing(
    app=app, sqlalchemy_engines=(engine.sync_engine, worker_engine.sync_engine), celery=True
)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("backend.main:app", host="0.0.0.0", port=8000, reload=True)
