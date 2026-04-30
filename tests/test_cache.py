"""Tests for vela.cache — semantic cache."""

import pytest

from vela.cache import _cosine_similarity, _make_cache_key, SemanticCache


class TestCacheHelpers:
    def test_make_cache_key_deterministic(self) -> None:
        emb = [0.1, 0.2, 0.3]
        assert _make_cache_key(emb) == _make_cache_key(emb)

    def test_make_cache_key_different(self) -> None:
        assert _make_cache_key([0.1, 0.2]) != _make_cache_key([0.3, 0.4])

    def test_cosine_similarity_identical(self) -> None:
        v = [1.0, 0.0, 0.0]
        assert abs(_cosine_similarity(v, v) - 1.0) < 1e-6

    def test_cosine_similarity_orthogonal(self) -> None:
        a = [1.0, 0.0]
        b = [0.0, 1.0]
        assert abs(_cosine_similarity(a, b)) < 1e-6

    def test_cosine_similarity_zero_vector(self) -> None:
        assert _cosine_similarity([0.0, 0.0], [1.0, 0.0]) == 0.0


class TestSemanticCache:
    def test_stats_initial(self) -> None:
        cache = SemanticCache(redis_url="redis://localhost:6379/15")
        stats = cache.stats()
        assert stats["total_hits"] == 0
        assert stats["total_misses"] == 0
        assert stats["hit_rate"] == 0.0

    @pytest.mark.asyncio
    async def test_get_returns_none_when_disabled(self) -> None:
        cache = SemanticCache(redis_url="redis://localhost:6379/15")
        cache._enabled = False
        result = await cache.get([0.1, 0.2, 0.3])
        assert result is None
        assert cache.stats()["total_misses"] == 1

    @pytest.mark.asyncio
    async def test_put_noop_when_disabled(self) -> None:
        cache = SemanticCache(redis_url="redis://localhost:6379/15")
        cache._enabled = False
        await cache.put([0.1], {"answer": "test"})  # Should not raise

    @pytest.mark.asyncio
    async def test_flush_returns_zero_when_disabled(self) -> None:
        cache = SemanticCache(redis_url="redis://localhost:6379/15")
        cache._enabled = False
        assert await cache.flush() == 0

    @pytest.mark.asyncio
    async def test_ping_false_when_disabled(self) -> None:
        cache = SemanticCache(redis_url="redis://localhost:6379/15")
        cache._enabled = False
        assert await cache.ping() is False
