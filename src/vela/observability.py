"""Observability: OpenTelemetry tracing, Prometheus metrics, health checks.

Provides a single ``setup_observability(app)`` function to wire all
instrumentation into the FastAPI application.
"""

import os
import time
import uuid
from typing import Dict, Optional

from fastapi import FastAPI, Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from vela.logger import get_logger


logger = get_logger("observability")


# ---------------------------------------------------------------------------
# OpenTelemetry tracing
# ---------------------------------------------------------------------------

_tracer = None  # Lazily initialized


def _init_tracer() -> Optional[object]:
    """Initialize OpenTelemetry tracer if OTLP endpoint is configured."""
    global _tracer
    if _tracer is not None:
        return _tracer

    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
    if not endpoint:
        logger.info("OTEL_EXPORTER_OTLP_ENDPOINT not set — tracing disabled")
        return None

    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        resource = Resource.create({"service.name": "vela"})
        provider = TracerProvider(resource=resource)
        exporter = OTLPSpanExporter(endpoint=endpoint, insecure=True)
        provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)
        _tracer = trace.get_tracer("vela")
        logger.info(f"OpenTelemetry tracing enabled → {endpoint}")
        return _tracer
    except ImportError:
        logger.warning("opentelemetry packages not installed — tracing disabled")
        return None
    except Exception as e:
        logger.warning(f"Failed to initialize OpenTelemetry: {e}")
        return None


def get_tracer() -> Optional[object]:
    """Return the global tracer, initializing if needed."""
    return _init_tracer()


class SpanContext:
    """Context manager for creating OTel spans with automatic status/latency."""

    def __init__(self, name: str) -> None:
        self.name = name
        self._span: Optional[object] = None
        self._start: float = 0.0

    def __enter__(self) -> "SpanContext":
        tracer = get_tracer()
        self._start = time.monotonic()
        if tracer is not None:
            self._span = tracer.start_span(self.name)  # type: ignore[union-attr]
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        elapsed_ms = (time.monotonic() - self._start) * 1000
        if self._span is not None:
            try:
                from opentelemetry.trace import StatusCode

                self._span.set_attribute("latency_ms", elapsed_ms)  # type: ignore[union-attr]
                if exc_type is not None:
                    self._span.set_status(StatusCode.ERROR, str(exc_val))  # type: ignore[union-attr]
                else:
                    self._span.set_status(StatusCode.OK)  # type: ignore[union-attr]
                self._span.end()  # type: ignore[union-attr]
            except Exception:
                pass

    def set_attribute(self, key: str, value: object) -> None:
        """Set an attribute on the active span."""
        if self._span is not None:
            try:
                self._span.set_attribute(key, value)  # type: ignore[union-attr]
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Prometheus metrics
# ---------------------------------------------------------------------------

_queries_total = None
_cache_hits_total = None
_llm_latency_histogram = None
_metrics_initialized = False


def _init_prometheus(app: FastAPI) -> None:
    """Set up prometheus-fastapi-instrumentator and custom metrics."""
    global _queries_total, _cache_hits_total, _llm_latency_histogram, _metrics_initialized
    if _metrics_initialized:
        return

    try:
        from prometheus_client import Counter, Histogram
        from prometheus_fastapi_instrumentator import Instrumentator

        Instrumentator(
            should_group_status_codes=True,
            should_ignore_untemplated=True,
            excluded_handlers=["/metrics", "/health"],
        ).instrument(app).expose(app, endpoint="/metrics")

        _queries_total = Counter(
            "vela_queries_total",
            "Total number of search/chat queries processed",
        )
        _cache_hits_total = Counter(
            "vela_cache_hits_total",
            "Total number of semantic cache hits",
        )
        _llm_latency_histogram = Histogram(
            "vela_llm_latency_seconds",
            "LLM call latency in seconds",
            buckets=(0.1, 0.5, 1.0, 2.0, 5.0),
        )
        _metrics_initialized = True
        logger.info("Prometheus metrics enabled at /metrics")
    except ImportError:
        logger.warning("prometheus packages not installed — metrics disabled")
    except Exception as e:
        logger.warning(f"Failed to initialize Prometheus: {e}")


def inc_queries() -> None:
    """Increment the vela_queries_total counter."""
    if _queries_total is not None:
        _queries_total.inc()


def inc_cache_hits() -> None:
    """Increment the vela_cache_hits_total counter."""
    if _cache_hits_total is not None:
        _cache_hits_total.inc()


def observe_llm_latency(seconds: float) -> None:
    """Record an LLM call latency observation."""
    if _llm_latency_histogram is not None:
        _llm_latency_histogram.observe(seconds)


# ---------------------------------------------------------------------------
# Request ID middleware
# ---------------------------------------------------------------------------


class RequestIdMiddleware(BaseHTTPMiddleware):
    """Inject X-Request-ID into every request/response for log correlation."""

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
        request.state.request_id = request_id

        start = time.monotonic()
        response = await call_next(request)
        elapsed = time.monotonic() - start

        response.headers["X-Request-ID"] = request_id
        logger.info(
            f"{request.method} {request.url.path} "
            f"status={response.status_code} "
            f"duration={elapsed:.3f}s "
            f"request_id={request_id}"
        )
        return response


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------


async def deep_health_check(
    vespa_app: object,
    cache: Optional[object] = None,
) -> Dict[str, object]:
    """Run deep health checks against all dependencies.

    Returns:
        Dict with status (ok|degraded|down), individual checks, and latency_ms.
    """
    checks: Dict[str, str] = {}
    latency_ms: Dict[str, float] = {}
    all_ok = True

    # Vespa ping
    t0 = time.monotonic()
    try:
        # pyvespa Vespa objects support .query() — use a trivial query
        res = vespa_app.query(  # type: ignore[union-attr]
            body={"yql": "select * from sources * where true", "hits": 0}
        )
        status_code = getattr(res, "status_code", 200)
        if status_code < 400:
            checks["vespa"] = "ok"
        else:
            checks["vespa"] = "degraded"
            all_ok = False
    except Exception as e:
        checks["vespa"] = f"down: {e}"
        all_ok = False
    latency_ms["vespa"] = round((time.monotonic() - t0) * 1000, 1)

    # Redis ping
    if cache is not None:
        t0 = time.monotonic()
        try:
            reachable = await cache.ping()  # type: ignore[union-attr]
            checks["redis"] = "ok" if reachable else "down"
            if not reachable:
                all_ok = False
        except Exception as e:
            checks["redis"] = f"down: {e}"
            all_ok = False
        latency_ms["redis"] = round((time.monotonic() - t0) * 1000, 1)

    # LLM reachability (OpenRouter)
    t0 = time.monotonic()
    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if api_key:
        try:
            import httpx

            async with httpx.AsyncClient(timeout=5.0) as client:
                base_url = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
                resp = await client.get(
                    f"{base_url}/models",
                    headers={"Authorization": f"Bearer {api_key}"},
                )
                checks["llm"] = "ok" if resp.status_code < 400 else "degraded"
                if resp.status_code >= 400:
                    all_ok = False
        except Exception as e:
            checks["llm"] = f"down: {e}"
            all_ok = False
    else:
        checks["llm"] = "unconfigured"
    latency_ms["llm"] = round((time.monotonic() - t0) * 1000, 1)

    # Determine overall status
    has_down = any("down" in str(v) for v in checks.values())
    if has_down:
        overall = "down"
    elif not all_ok:
        overall = "degraded"
    else:
        overall = "ok"

    return {
        "status": overall,
        "checks": checks,
        "latency_ms": latency_ms,
    }


# ---------------------------------------------------------------------------
# Setup entry point
# ---------------------------------------------------------------------------


def setup_observability(app: FastAPI) -> None:
    """Wire all observability into the FastAPI application.

    Call this once during app startup.
    """
    # Request ID middleware
    app.add_middleware(RequestIdMiddleware)

    # Prometheus
    _init_prometheus(app)

    # OpenTelemetry (lazy — just ensure module-level init runs)
    _init_tracer()

    logger.info("Observability setup complete")
