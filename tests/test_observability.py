"""Tests for vela.observability — metrics, health checks, request ID."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from vela.observability import (
    RequestIdMiddleware,
    SpanContext,
    inc_cache_hits,
    inc_queries,
    observe_llm_latency,
)


class TestSpanContext:
    def test_span_context_no_tracer(self) -> None:
        """SpanContext should work gracefully without OpenTelemetry configured."""
        with SpanContext("test_span") as span:
            span.set_attribute("key", "value")
        # No exception raised = pass

    def test_span_context_set_attribute_noop(self) -> None:
        ctx = SpanContext("test")
        ctx._span = None
        ctx.set_attribute("x", 1)  # Should not raise


class TestMetricHelpers:
    def test_inc_queries_noop(self) -> None:
        """Should not raise even when prometheus is not initialized."""
        inc_queries()

    def test_inc_cache_hits_noop(self) -> None:
        inc_cache_hits()

    def test_observe_llm_latency_noop(self) -> None:
        observe_llm_latency(1.5)


class TestHealthCheck:
    @pytest.mark.asyncio
    async def test_health_with_mock_vespa(self) -> None:
        from vela.observability import deep_health_check

        mock_vespa = MagicMock()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_vespa.query.return_value = mock_response

        result = await deep_health_check(mock_vespa, cache=None)
        assert result["status"] in ("ok", "degraded", "down")
        assert "vespa" in result["checks"]
        assert "vespa" in result["latency_ms"]

    @pytest.mark.asyncio
    async def test_health_vespa_down(self) -> None:
        from vela.observability import deep_health_check

        mock_vespa = MagicMock()
        mock_vespa.query.side_effect = ConnectionError("refused")

        result = await deep_health_check(mock_vespa, cache=None)
        assert "down" in str(result["checks"]["vespa"])
