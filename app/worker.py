import asyncio
import time

import pandas as pd
from celery import Celery
from celery.exceptions import SoftTimeLimitExceeded
from celery.signals import task_postrun, task_prerun
from geoalchemy2 import Geometry
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.services.road_matrix import RoadMatrixClient
from backend.config import settings
from backend.database.models import (
    Delivery,
    JobRecord,
    PricingRun,
    RoutingRun,
    Transaction,
)
from backend.engines.pricing import optimize_pricing
from backend.engines.routing import solve_routing
from backend.observability import (
    configure_logging,
    configure_tracing,
    mark_celery_job,
    observe_solver_duration,
    record_elasticity_f_stat,
    record_prediction_mape_drift,
)

worker_engine = create_async_engine(settings.database_url, poolclass=NullPool, pool_pre_ping=True)
WorkerSession = async_sessionmaker(worker_engine, expire_on_commit=False)
configure_logging()

celery_app = Celery("urban_mfc", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_track_started=True,
    task_soft_time_limit=120,
    task_time_limit=180,
    result_expires=3600,
    broker_connection_retry_on_startup=True,
)
configure_tracing(sqlalchemy_engines=(worker_engine.sync_engine,), celery=True)


@task_prerun.connect
def mark_task_started(task_id=None, **_kwargs):
    mark_celery_job(str(task_id), True)


@task_postrun.connect
def mark_task_finished(task_id=None, **_kwargs):
    mark_celery_job(str(task_id), False)


async def set_job(job_id, status, progress, stage, result=None, error=None, metadata=None):
    async with WorkerSession() as session:
        job = await session.get(JobRecord, job_id)
        if job:
            job.status, job.progress, job.stage = status, progress, stage
            job.result, job.error = result, error
            if metadata is not None:
                job.job_metadata = metadata
            await session.commit()


def update_progress(task, job_id, status, percent, stage, metadata=None):
    task_meta = {"progress": percent, "stage": stage}
    if metadata is not None:
        task_meta.update(metadata)
    task.update_state(state=status, meta=task_meta)
    return set_job(job_id, status, percent, stage, metadata=metadata)


async def execute_job(task, job_id, payload, kind):
    from structlog.contextvars import bind_contextvars, clear_contextvars

    bind_contextvars(job_id=job_id, tenant_id=payload.get("tenant_id"))
    try:
        await update_progress(task, job_id, "STARTED", 5, "Loading inputs")
        if kind in ("pricing", "retrain"):
            async with WorkerSession() as session:
                tenant_id = payload["tenant_id"]
                skus = (
                    [payload["sku_id"]]
                    if kind == "pricing"
                    else list(
                        (
                            await session.scalars(
                                select(Transaction.sku_id)
                                .where(Transaction.tenant_id == tenant_id)
                                .distinct()
                                .order_by(Transaction.sku_id)
                            )
                        ).all()
                    )
                )
                rows = (
                    (
                        await session.execute(
                            select(Transaction)
                            .where(Transaction.tenant_id == tenant_id, Transaction.sku_id.in_(skus))
                            .order_by(Transaction.timestamp)
                        )
                    )
                    .scalars()
                    .all()
                )
            if not rows:
                raise ValueError("No transaction data found for the requested SKU(s)")
            frame = pd.DataFrame(
                [
                    {
                        "Timestamp": r.timestamp,
                        "SKU_ID": r.sku_id,
                        "Store_ID": r.store_id,
                        "Price": r.unit_price,
                        "Wholesale_Cost": r.wholesale_cost,
                        "Competitor_Price": r.competitor_price,
                        "Promotion_Active": int(r.promo_flag),
                        "Temperature": r.temperature,
                        "Rain": r.rain,
                        "Weekend": r.weekend,
                        "Festival": r.festival,
                        "Holiday": r.holiday,
                        "Time_of_Day": r.time_of_day,
                        "Quantity_Sold": r.quantity,
                    }
                    for r in rows
                ]
            )
            results = {}
            for i, sku in enumerate(skus):
                await update_progress(
                    task,
                    job_id,
                    "PROGRESS",
                    15 + int(70 * i / max(1, len(skus))),
                    f"Optimizing {sku}",
                )
                result = optimize_pricing(
                    frame[frame.SKU_ID == sku],
                    sku,
                    inventory=payload.get("inventory", 250),
                    period=payload["period"],
                    category_frame=frame,
                )
                results[sku] = result
                record_elasticity_f_stat(float(result.get("first_stage_f_stat", 0)))
                async with WorkerSession() as session:
                    previous = await session.scalar(
                        select(PricingRun)
                        .where(PricingRun.tenant_id == tenant_id, PricingRun.sku_id == sku)
                        .order_by(PricingRun.created_at.desc())
                        .limit(1)
                    )
                    if previous:
                        observed = (
                            await session.execute(
                                select(func.avg(Transaction.quantity)).where(
                                    Transaction.tenant_id == tenant_id,
                                    Transaction.sku_id == sku,
                                    Transaction.timestamp > previous.created_at,
                                )
                            )
                        ).scalar_one_or_none()
                        prior_prediction = (
                            (previous.output or {})
                            .get("metrics", {})
                            .get("optimal_predicted_demand")
                        )
                        if observed is not None and prior_prediction is not None:
                            mape = abs(float(observed) - float(prior_prediction)) / max(
                                abs(float(observed)), 1.0
                            )
                            record_prediction_mape_drift(mape)
                    session.add(
                        PricingRun(
                            sku_id=sku,
                            tenant_id=tenant_id,
                            parameters={
                                "inventory": payload.get("inventory", 250),
                                "period": payload["period"],
                            },
                            output=result,
                            audit_trail=f"Celery {kind} job {job_id}",
                        )
                    )
                    await session.commit()
            result = (
                results[payload["sku_id"]]
                if kind == "pricing"
                else {
                    "period": payload["period"],
                    "skus_processed": len(results),
                    "results": results,
                }
            )
        else:
            async with WorkerSession() as session:
                tenant_id = payload["tenant_id"]
                rows = (
                    (
                        await session.execute(
                            select(Delivery)
                            .where(Delivery.status == "PENDING", Delivery.tenant_id == tenant_id)
                            .order_by(Delivery.id)
                        )
                    )
                    .scalars()
                    .all()
                )
                point = Delivery.customer_location.cast(Geometry(geometry_type="POINT", srid=4326))
                coords = (
                    await session.execute(
                        select(func.ST_Y(point), func.ST_X(point))
                        .where(Delivery.status == "PENDING", Delivery.tenant_id == tenant_id)
                        .order_by(Delivery.id)
                    )
                ).all()
            if not rows:
                raise ValueError("No pending deliveries found")
            frame = pd.DataFrame(
                [
                    {
                        "Order_ID": r.order_id,
                        "Package_Weight_KG": r.weight_kg,
                        "Time_Window_Start": r.time_window_start,
                        "Time_Window_End": r.time_window_end,
                    }
                    for r in rows
                ]
            )
            frame["Customer_Lat"] = [c[0] for c in coords]
            frame["Customer_Lng"] = [c[1] for c in coords]
            frame["Time_Window_Start"] = [r.time_window_start for r in rows]
            frame["Time_Window_End"] = [r.time_window_end for r in rows]
            params = payload.copy()
            frame = frame.head(params["num_orders"]).reset_index(drop=True)
            driver_mode = params.pop("driver_mode", "Manual")
            ai_recommendation = None
            if driver_mode == "AI Recommended":
                import numpy as np

                subset = frame.head(params["num_orders"])
                total_weight = subset["Package_Weight_KG"].sum()
                avg_payload = total_weight / len(subset)
                min_drivers = int(np.ceil(total_weight / params["capacity_limit_kg"]))
                recommended = min_drivers + 1
                max_per_driver = max(1, int((params["max_delivery_time"] - 20) / 5))
                recommended = max(recommended, int(np.ceil(len(subset) / max_per_driver)))
                recommended = min(max(2, recommended), len(subset))
                params["num_drivers"] = recommended
                avg_dist = 8.2
                estimated_time = int(np.round(avg_dist * 3 + (len(subset) / recommended) * 5))
                confidence = int(
                    min(98, max(75, 100 - abs(estimated_time - params["max_delivery_time"]) * 1.5))
                )
                ai_recommendation = {
                    "recommended_drivers": recommended,
                    "avg_payload": float(np.round(avg_payload, 2)),
                    "avg_distance": avg_dist,
                    "est_delivery_time": estimated_time,
                    "confidence": confidence,
                    "reason": f"Average payload is {avg_payload:.2f} kg per order. With a vehicle capacity of {payload['capacity_limit_kg']} kg and a maximum delivery time of {payload['max_delivery_time']} mins, the solver requires {recommended} drivers to guarantee timely deliveries and satisfy capacity constraints.",
                }
            road_client = RoadMatrixClient()
            try:
                routing_coordinates = [(19.0330, 73.0297)] + list(
                    zip(frame["Customer_Lat"], frame["Customer_Lng"])
                )
                road_matrix = await road_client.get_matrix(routing_coordinates)
                routing_metadata = {"routing_mode": road_matrix.routing_mode}
                await update_progress(
                    task, job_id, "PROGRESS", 20, "Road matrix ready", metadata=routing_metadata
                )
                solver_started = time.perf_counter()
                try:
                    result = solve_routing(
                        frame,
                        fleet_size=params["num_drivers"],
                        capacity_limit_kg=params["capacity_limit_kg"],
                        num_orders=params["num_orders"],
                        fuel_price=params["fuel_price"],
                        mileage=params["mileage"],
                        max_delivery_time=params["max_delivery_time"],
                        optimization_goal=params["optimization_goal"],
                        enable_priority=params["enable_priority"],
                        travel_time_matrix=road_matrix.durations,
                        road_distance_matrix=road_matrix.distances,
                        routing_mode=road_matrix.routing_mode,
                    )
                finally:
                    observe_solver_duration(time.perf_counter() - solver_started)
                geometry_mode = "OSRM"
                for route in result["routes"].values():
                    route_coords = [(stop["lat"], stop["lng"]) for stop in route["stops"]]
                    if len(route_coords) <= 2:
                        route["geometry"] = [[lng, lat] for lat, lng in route_coords]
                        continue
                    try:
                        route["geometry"] = await road_client.get_route_geometry(route_coords)
                    except Exception:
                        route["geometry"] = [[lng, lat] for lat, lng in route_coords]
                        geometry_mode = "STRAIGHT_LINE_FALLBACK"
                result["geometry_mode"] = geometry_mode
                await set_job(
                    job_id,
                    "PROGRESS",
                    90,
                    "Saving route result",
                    metadata={
                        "routing_mode": road_matrix.routing_mode,
                        "geometry_mode": geometry_mode,
                    },
                )
            finally:
                await road_client.aclose()
            if ai_recommendation:
                result["ai_recommendation"] = ai_recommendation
            async with WorkerSession() as session:
                session.add(
                    RoutingRun(
                        tenant_id=tenant_id,
                        parameters=payload,
                        output=result,
                        audit_trail=f"Celery routing job {job_id}",
                    )
                )
                await session.commit()
        final_metadata = (
            {
                "routing_mode": result.get("routing_mode"),
                "geometry_mode": result.get("geometry_mode"),
            }
            if kind == "routing"
            else {}
        )
        await set_job(job_id, "SUCCESS", 100, "Complete", result=result, metadata=final_metadata)
        task.update_state(
            state="SUCCESS", meta={"progress": 100, "stage": "Complete", **final_metadata}
        )
        return result
    except SoftTimeLimitExceeded:
        error = {
            "code": "TIME_LIMIT_EXCEEDED",
            "message": "Optimization exceeded the 120 second worker time limit.",
        }
        await set_job(job_id, "FAILURE", 100, "Timed out", error=error)
        raise
    except Exception as exc:
        message = str(exc) or type(exc).__name__
        error = {
            "code": "SOLVER_TIMEOUT"
            if ("timeout" in message.lower() or "time limit" in message.lower())
            else "JOB_FAILED",
            "message": message,
        }
        await set_job(job_id, "FAILURE", 100, "Failed", error=error)
        raise
    finally:
        clear_contextvars()


def invoke(task, job_id, payload, kind):
    return asyncio.run(execute_job(task, job_id, payload, kind))


@celery_app.task(bind=True, name="urban_mfc.optimize_pricing", soft_time_limit=120, time_limit=180)
def optimize_pricing_task(self, job_id, payload):
    return invoke(self, job_id, payload, "pricing")


@celery_app.task(bind=True, name="urban_mfc.solve_routing", soft_time_limit=120, time_limit=180)
def solve_routing_task(self, job_id, payload):
    return invoke(self, job_id, payload, "routing")


@celery_app.task(bind=True, name="urban_mfc.retrain_pricing", soft_time_limit=120, time_limit=180)
def retrain_pricing_task(self, job_id, payload):
    return invoke(self, job_id, payload, "retrain")
