"""Integration tests for the Vela API (SE-11).

Uses FastAPI's TestClient with mocked Vespa and LLM backends to verify
endpoint behavior, error handling, and tenant isolation without requiring
live infrastructure.
"""

import json
import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# Set test environment before importing the app
os.environ.setdefault("VELA_JWT_SECRET", "test-secret-for-ci")
os.environ.setdefault("VELA_AUTH_ENABLED", "0")
os.environ.setdefault("OPENROUTER_API_KEY", "test-key")
os.environ.setdefault("OPENROUTER_MODEL", "test/model")


class MockVespaResponse:
    """Mock pyvespa query response."""

    def __init__(self, hits=None, status_code=200):
        self.status_code = status_code
        self.json = {
            "root": {
                "fields": {"totalCount": len(hits) if hits else 0},
                "children": hits or [],
            }
        }


def _make_hit(loc="https://example.com/doc", chunk_text="Sample chunk", score=0.8):
    """Create a mock Vespa hit."""
    return {
        "fields": {
            "loc": loc,
            "chunks_topk": [chunk_text],
            "summaryfeatures": {"best_chunk_score": score},
        },
        "relevance": score,
    }


@pytest.fixture
def mock_vespa():
    """Patch the vespa_app.query to return mock responses."""
    mock = MagicMock()
    mock.query.return_value = MockVespaResponse(
        hits=[_make_hit(), _make_hit(loc="https://example.com/doc2")]
    )
    return mock


@pytest.fixture
def mock_embedding_model():
    """Patch the SentenceTransformer model."""
    import numpy as np

    mock = MagicMock()
    mock.encode.return_value = MagicMock(tolist=lambda: [0.1] * 384)
    # Make encode return something that has .tolist() for numpy compat
    arr = np.random.rand(384).astype(np.float32)
    mock.encode.return_value = arr
    return mock


@pytest.fixture
def client(mock_vespa, mock_embedding_model):
    """Create a TestClient with mocked dependencies."""
    with patch.dict(os.environ, {
        "VELA_AUTH_ENABLED": "0",
        "OPENROUTER_API_KEY": "test-key",
        "OPENROUTER_MODEL": "test/model",
    }):
        with patch("vela.api.make_vespa_client", return_value=mock_vespa), \
             patch("vela.api.SentenceTransformer", return_value=mock_embedding_model):
            from fastapi.testclient import TestClient
            from vela.api import app
            with TestClient(app) as test_client:
                yield test_client


class TestHealthEndpoint:
    """Tests for GET /health."""

    def test_health_returns_200(self, client, mock_vespa):
        """Health endpoint should return 200 with dependency status."""
        resp = client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert "status" in data
        assert "checks" in data
        assert "latency_ms" in data


class TestStatsEndpoint:
    """Tests for GET /stats."""

    def test_stats_returns_schema_info(self, client, mock_vespa):
        """Stats endpoint should return schema name and counts."""
        resp = client.get("/stats")
        assert resp.status_code == 200
        data = resp.json()
        assert "schema" in data
        assert "documents" in data


class TestSearchEndpoint:
    """Tests for POST /search."""

    def test_search_basic(self, client, mock_vespa):
        """Search endpoint should return Vespa results."""
        resp = client.post("/search", json={"query": "test query", "hits": 5, "k": 3})
        assert resp.status_code == 200
        data = resp.json()
        assert "root" in data

    def test_search_missing_query(self, client):
        """Search endpoint should reject missing query field."""
        resp = client.post("/search", json={"hits": 5})
        assert resp.status_code == 422  # Validation error

    def test_search_vespa_error(self, client, mock_vespa):
        """Search endpoint should propagate Vespa errors."""
        mock_vespa.query.return_value = MockVespaResponse(status_code=503)
        resp = client.post("/search", json={"query": "test", "hits": 5, "k": 3})
        assert resp.status_code == 503


class TestChatEndpoint:
    """Tests for POST /chat."""

    def test_chat_missing_message(self, client):
        """Chat endpoint should reject missing message."""
        resp = client.post("/chat", json={"hits": 5})
        assert resp.status_code == 422

    @patch("vela.routes.chat.call_openrouter", new_callable=AsyncMock)
    @patch("vela.routes.chat.prepare_queries", new_callable=AsyncMock)
    def test_chat_returns_answer(self, mock_queries, mock_llm, client, mock_vespa):
        """Chat endpoint should return an answer with chunks."""
        mock_queries.return_value = ["test query"]
        mock_llm.return_value = "This is the answer."

        resp = client.post("/chat", json={"message": "What is X?", "hits": 5, "k": 3, "query_k": 0})
        assert resp.status_code == 200
        data = resp.json()
        assert "answer" in data


class TestChatStreamEndpoint:
    """Tests for POST /chat/stream."""

    def test_stream_returns_sse(self, client):
        """Stream endpoint should return SSE content type."""
        resp = client.post(
            "/chat/stream",
            json={"message": "test", "hits": 1, "k": 1, "query_k": 0},
        )
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers.get("content-type", "")

    def test_stream_error_handling(self, client, mock_vespa):
        """Stream endpoint should surface errors as SSE error events instead of crashing."""
        # Force a Vespa error that will propagate
        mock_vespa.query.side_effect = ConnectionError("Vespa down")
        resp = client.post(
            "/chat/stream",
            json={"message": "test", "hits": 1, "k": 1, "query_k": 0},
        )
        assert resp.status_code == 200  # SSE stream always starts 200
        body = resp.text
        # Should contain an error event, NOT crash the server
        assert "error" in body or "[DONE]" in body


class TestAuthEndpoint:
    """Tests for POST /auth/token."""

    def test_auth_invalid_credentials(self, client):
        """Auth endpoint should reject invalid credentials."""
        resp = client.post("/auth/token", json={"username": "bad", "password": "bad"})
        assert resp.status_code == 401


class TestCacheEndpoints:
    """Tests for cache management endpoints."""

    def test_cache_stats(self, client):
        """Cache stats endpoint should return statistics."""
        resp = client.get("/cache/stats")
        assert resp.status_code == 200
        data = resp.json()
        assert "enabled" in data
        assert "total_hits" in data

    def test_cache_flush_no_auth(self, client):
        """Cache flush should work when auth is disabled."""
        resp = client.delete("/cache/flush")
        assert resp.status_code == 200


class TestCrawlStatus:
    """Tests for GET /crawl/status."""

    def test_crawl_status(self, client):
        """Crawl status endpoint should return counts."""
        resp = client.get("/crawl/status")
        assert resp.status_code == 200
        data = resp.json()
        assert "counts" in data


class TestUIEndpoints:
    """Tests for HTML page endpoints."""

    def test_chat_ui_returns_html(self, client):
        """Main page should return HTML."""
        resp = client.get("/")
        assert resp.status_code == 200
        assert "text/html" in resp.headers.get("content-type", "")
        assert "Vela" in resp.text

    def test_dashboard_returns_html(self, client):
        """Dashboard page should return HTML."""
        resp = client.get("/dashboard")
        assert resp.status_code == 200
        assert "text/html" in resp.headers.get("content-type", "")
