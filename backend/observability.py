"""Structured request logs, distributed tracing, and shared worker metrics."""

from __future__ import annotations

import logging
import os
import re
import time
from uuid import uuid4

import structlog
from prometheus_client import REGISTRY
from prometheus_client.core import (
    GaugeMetricFamily,
    HistogramMetricFamily,
)
from redis import Redis
from starlette.types import ASGIApp, Receive, Scope, Send

from backend.config import settings

_JOB_RE = re.compile(r"/api/jobs/([0-9a-fA-F-]{36})")
_REDIS = Redis.from_url(
    settings.redis_url, decode_responses=True, socket_connect_timeout=0.2, socket_timeout=0.2
)
_METRIC_PREFIX = "urban_mfc:metrics:"
_BUCKETS = (0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120, float("inf"))
_TRACING_PROVIDER_SET = False
_INSTRUMENTED_APPS: set[int] = set()
_INSTRUMENTED_ENGINES: set[int] = set()
_CELERY_INSTRUMENTED = False
_REDIS_INSTRUMENTED = False


def _ensure_correlation_fields(_logger, _method_name, event_dict: dict) -> dict:
    for name in ("request_id", "tenant_id", "job_id"):
        event_dict.setdefault(name, None)
    return event_dict


def configure_logging() -> None:
    """Emit application and standard-library records as one-line JSON."""
    timestamper = structlog.processors.TimeStamper(fmt="iso", utc=True, key="timestamp")
    pre_chain = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        timestamper,
        _ensure_correlation_fields,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]
    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=pre_chain,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.JSONRenderer(),
        ],
    )
    handler = logging.StreamHandler()
    handler.setFormatter(formatter)
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(os.getenv("LOG_LEVEL", "INFO").upper())
    structlog.configure(
        processors=pre_chain + [structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )


class CorrelationIdMiddleware:
    """Add request, tenant and job context to logs and return the request ID."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        from structlog.contextvars import bind_contextvars, clear_contextvars

        headers = {key.lower(): value for key, value in scope.get("headers", [])}
        supplied_id = headers.get(b"x-request-id", b"").decode("ascii", errors="ignore")[:128]
        request_id = (
            supplied_id if re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", supplied_id) else str(uuid4())
        )
        path = scope.get("path", "")
        match = _JOB_RE.search(path)
        tenant_id = None
        authorization = headers.get(b"authorization", b"").decode("latin1")
        if authorization.lower().startswith("bearer "):
            try:
                import jwt

                claims = jwt.decode(
                    authorization.split(None, 1)[1],
                    settings.jwt_secret,
                    algorithms=[settings.jwt_algorithm],
                    options={"verify_exp": False},
                )
                tenant_id = claims.get("tenant_id")
            except Exception:
                pass
        clear_contextvars()
        bind_contextvars(
            request_id=request_id, tenant_id=tenant_id, job_id=match.group(1) if match else None
        )
        started = time.perf_counter()
        status_code = 500

        async def send_with_request_id(message):
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                message["headers"] = list(message.get("headers", [])) + [
                    (b"x-request-id", request_id.encode("ascii"))
                ]
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            structlog.get_logger("http").info(
                "request_complete",
                method=scope.get("method"),
                path=path,
                status_code=status_code,
                duration_seconds=round(time.perf_counter() - started, 6),
            )
            clear_contextvars()


def _redis_increment(key: str, amount: float = 1) -> None:
    try:
        _REDIS.incrbyfloat(_METRIC_PREFIX + key, amount)
    except Exception:
        pass


def observe_solver_duration(seconds: float) -> None:
    try:
        pipe = _REDIS.pipeline()
        pipe.incrbyfloat(_METRIC_PREFIX + "solver_sum", seconds)
        pipe.incr(_METRIC_PREFIX + "solver_count")
        for bound in _BUCKETS:
            if seconds <= bound:
                pipe.incr(_METRIC_PREFIX + f"solver_bucket:{bound}")
        pipe.execute()
    except Exception:
        pass


def record_elasticity_f_stat(value: float) -> None:
    try:
        _REDIS.set(_METRIC_PREFIX + "pricing_elasticity_f_stat", value)
    except Exception:
        pass


def record_prediction_mape_drift(value: float) -> None:
    try:
        _REDIS.set(_METRIC_PREFIX + "prediction_mape_drift", value)
    except Exception:
        pass


def mark_celery_job(job_id: str, active: bool) -> None:
    try:
        if active:
            _REDIS.zadd(_METRIC_PREFIX + "active_jobs", {job_id: time.time()})
        else:
            _REDIS.zrem(_METRIC_PREFIX + "active_jobs", job_id)
    except Exception:
        pass


class RedisMetricsCollector:
    """Read shared worker observations when the API's /metrics is scraped."""

    def collect(self):
        try:
            _REDIS.zremrangebyscore(_METRIC_PREFIX + "active_jobs", "-inf", time.time() - 900)
            values = _REDIS.mget(
                _METRIC_PREFIX + "solver_sum",
                _METRIC_PREFIX + "solver_count",
                _METRIC_PREFIX + "pricing_elasticity_f_stat",
                _METRIC_PREFIX + "prediction_mape_drift",
            )
            solver_sum, _, f_stat, drift = values
            buckets = [
                (
                    "+Inf" if bound == float("inf") else str(bound),
                    int(_REDIS.get(_METRIC_PREFIX + f"solver_bucket:{bound}") or 0),
                )
                for bound in _BUCKETS
            ]
            histogram = HistogramMetricFamily(
                "solver_duration_seconds", "OR-Tools routing solver duration."
            )
            histogram.add_metric([], buckets, float(solver_sum or 0))
            yield histogram
            active = GaugeMetricFamily(
                "active_celery_jobs", "Celery jobs currently active (15 minute lease)."
            )
            active.add_metric([], float(_REDIS.zcard(_METRIC_PREFIX + "active_jobs")))
            yield active
            for name, description, value in (
                (
                    "pricing_elasticity_f_stat",
                    "Latest pricing first-stage elasticity F-statistic.",
                    f_stat,
                ),
                ("prediction_mape_drift", "Latest post-optimization sales forecast MAPE.", drift),
            ):
                gauge = GaugeMetricFamily(name, description)
                if value is not None:
                    gauge.add_metric([], float(value))
                yield gauge
        except Exception:
            # /metrics remains available while Redis is restarting.
            return


def register_metrics_collector() -> None:
    if not getattr(REGISTRY, "_urban_mfc_collector_registered", False):
        REGISTRY.register(RedisMetricsCollector())
        REGISTRY._urban_mfc_collector_registered = True


def configure_tracing(*, app=None, sqlalchemy_engines=(), celery: bool = False) -> None:
    """Instrument supported clients; export OTLP when configured, console on request."""
    global _TRACING_PROVIDER_SET, _CELERY_INSTRUMENTED, _REDIS_INSTRUMENTED
    from opentelemetry import trace
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider

    if not _TRACING_PROVIDER_SET:
        provider = TracerProvider(resource=Resource.create({"service.name": "urban-mfc"}))
        if settings.otel_exporter_otlp_endpoint:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
                OTLPSpanExporter,
            )
            from opentelemetry.sdk.trace.export import BatchSpanProcessor

            endpoint = settings.otel_exporter_otlp_endpoint.rstrip("/")
            if not endpoint.endswith("/v1/traces"):
                endpoint += "/v1/traces"
            provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
        elif settings.otel_console_export:
            from opentelemetry.sdk.trace.export import (
                BatchSpanProcessor,
                ConsoleSpanExporter,
            )

            provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))
        trace.set_tracer_provider(provider)
        _TRACING_PROVIDER_SET = True

    if app is not None and id(app) not in _INSTRUMENTED_APPS:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(app)
        _INSTRUMENTED_APPS.add(id(app))
    if sqlalchemy_engines:
        from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

        instrumentor = SQLAlchemyInstrumentor()
        for engine in sqlalchemy_engines:
            if id(engine) not in _INSTRUMENTED_ENGINES:
                instrumentor.instrument(engine=engine)
                _INSTRUMENTED_ENGINES.add(id(engine))
    if not _REDIS_INSTRUMENTED:
        try:
            from opentelemetry.instrumentation.redis import RedisInstrumentor

            RedisInstrumentor().instrument()
            _REDIS_INSTRUMENTED = True
        except Exception:
            logging.getLogger(__name__).exception(
                "Redis tracing instrumentation could not be enabled"
            )
    if celery and not _CELERY_INSTRUMENTED:
        from opentelemetry.instrumentation.celery import CeleryInstrumentor

        CeleryInstrumentor().instrument()
        _CELERY_INSTRUMENTED = True
