"""Semantic query cache backed by Redis.

Caches RAG pipeline results keyed by a hash of the query embedding vector.
On subsequent queries with cosine similarity > threshold, the cached answer
is returned immediately, skipping the full LLM call.
"""

import base64
import hashlib
import json
import os
import struct
import time
from typing import Dict, List, Optional

import numpy as np

from vela.logger import get_logger


logger = get_logger("cache")

_DEFAULT_TTL_SECONDS = 3600
_DEFAULT_SIMILARITY_THRESHOLD = 0.97


def _embedding_to_bytes(embedding: List[float]) -> bytes:
    """Pack a float list into raw bytes for hashing."""
    return struct.pack(f"{len(embedding)}f", *embedding)


def _make_cache_key(embedding: List[float]) -> str:
    """Compute base64(SHA-256(embedding_bytes)) as cache key."""
    raw = _embedding_to_bytes(embedding)
    digest = hashlib.sha256(raw).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii")


def _cosine_similarity(a: List[float], b: List[float]) -> float:
    """Compute cosine similarity between two vectors."""
    va = np.array(a, dtype=np.float32)
    vb = np.array(b, dtype=np.float32)
    dot = float(np.dot(va, vb))
    norm_a = float(np.linalg.norm(va))
    norm_b = float(np.linalg.norm(vb))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class SemanticCache:
    """Redis-backed semantic cache for RAG query results.

    Args:
        redis_url: Redis connection URL. Defaults to REDIS_URL env var.
        ttl_seconds: Cache entry TTL. Defaults to VELA_CACHE_TTL env var or 3600.
        similarity_threshold: Cosine similarity threshold for cache hits.
    """

    def __init__(
        self,
        redis_url: Optional[str] = None,
        ttl_seconds: Optional[int] = None,
        similarity_threshold: Optional[float] = None,
    ) -> None:
        self._redis_url = redis_url or os.getenv("REDIS_URL", "redis://localhost:6379/0")
        self._ttl = ttl_seconds or int(os.getenv("VELA_CACHE_TTL", str(_DEFAULT_TTL_SECONDS)))
        self._threshold = similarity_threshold or float(
            os.getenv("VELA_CACHE_SIMILARITY_THRESHOLD", str(_DEFAULT_SIMILARITY_THRESHOLD))
        )
        self._client: Optional[object] = None
        self._total_hits: int = 0
        self._total_misses: int = 0
        self._enabled: bool = True

    async def _get_client(self) -> object:
        """Lazily initialize the async Redis client."""
        if self._client is None:
            try:
                import redis.asyncio as aioredis

                self._client = aioredis.from_url(
                    self._redis_url,
                    decode_responses=False,
                    socket_connect_timeout=5,
                )
                # Verify connectivity
                await self._client.ping()  # type: ignore[union-attr]
                logger.info(f"Connected to Redis at {self._redis_url}")
            except Exception as e:
                logger.warning(f"Redis unavailable, cache disabled: {e}")
                self._enabled = False
                self._client = None
                raise
        return self._client  # type: ignore[return-value]

    async def get(
        self, query_embedding: List[float], tenant_id: Optional[str] = None
    ) -> Optional[Dict[str, object]]:
        """Look up a cached result by query embedding.

        Returns:
            Cached result dict if a semantically similar query was found, else None.
        """
        if not self._enabled:
            self._total_misses += 1
            return None

        try:
            client = await self._get_client()
            cache_key = _make_cache_key(query_embedding)
            prefix = f"vela:cache:{tenant_id}:" if tenant_id else "vela:cache:global:"

            raw = await client.get(f"{prefix}{cache_key}")  # type: ignore[union-attr]
            if raw is not None:
                entry = json.loads(raw)
                stored_embedding = entry.get("embedding", [])
                sim = _cosine_similarity(query_embedding, stored_embedding)
                if sim >= self._threshold:
                    self._total_hits += 1
                    logger.info(f"Cache hit (similarity={sim:.4f}, key={cache_key[:16]}...)")
                    return entry.get("result")

            self._total_misses += 1
            return None
        except Exception as e:
            logger.warning(f"Cache lookup failed: {e}")
            self._total_misses += 1
            return None

    async def put(
        self,
        query_embedding: List[float],
        result: Dict[str, object],
        tenant_id: Optional[str] = None,
    ) -> None:
        """Store a result in the cache with the configured TTL.

        Args:
            query_embedding: The query embedding vector used as key seed.
            result: The RAG pipeline result to cache.
            tenant_id: Optional tenant identifier for namespace isolation.
        """
        if not self._enabled:
            return

        try:
            client = await self._get_client()
            cache_key = _make_cache_key(query_embedding)
            prefix = f"vela:cache:{tenant_id}:" if tenant_id else "vela:cache:global:"
            
            entry = {
                "embedding": query_embedding,
                "result": result,
                "cached_at": time.time(),
            }
            await client.setex(  # type: ignore[union-attr]
                f"{prefix}{cache_key}",
                self._ttl,
                json.dumps(entry, default=str).encode("utf-8"),
            )
            logger.info(f"Cached result (key={cache_key[:16]}..., ttl={self._ttl}s)")
        except Exception as e:
            logger.warning(f"Cache store failed: {e}")

    async def flush(self, tenant_id: Optional[str] = None) -> int:
        """Delete all cached entries. Returns count of deleted keys.
        If tenant_id is provided, deletes only that tenant's entries."""
        if not self._enabled:
            return 0

        try:
            client = await self._get_client()
            keys = []
            prefix = f"vela:cache:{tenant_id}:*" if tenant_id else "vela:cache:*"
            async for key in client.scan_iter(match=prefix):  # type: ignore[union-attr]
                keys.append(key)
            if keys:
                deleted = await client.delete(*keys)  # type: ignore[union-attr]
                logger.info(f"Flushed {deleted} cache entries")
                return int(deleted)
            return 0
        except Exception as e:
            logger.warning(f"Cache flush failed: {e}")
            return 0

    async def size(self) -> int:
        """Return approximate count of cached entries."""
        if not self._enabled:
            return 0
        try:
            client = await self._get_client()
            count = 0
            async for _ in client.scan_iter(match="vela:cache:*"):  # type: ignore[union-attr]
                count += 1
            return count
        except Exception:
            return 0

    def stats(self) -> Dict[str, object]:
        """Return cache hit/miss statistics."""
        total = self._total_hits + self._total_misses
        hit_rate = self._total_hits / total if total > 0 else 0.0
        return {
            "enabled": self._enabled,
            "total_hits": self._total_hits,
            "total_misses": self._total_misses,
            "hit_rate": round(hit_rate, 4),
        }

    async def ping(self) -> bool:
        """Check Redis connectivity."""
        if not self._enabled:
            return False
        try:
            client = await self._get_client()
            return bool(await client.ping())  # type: ignore[union-attr]
        except Exception:
            return False
