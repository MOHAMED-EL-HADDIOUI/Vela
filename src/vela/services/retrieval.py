import asyncio
from functools import partial
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException
from vela import dependencies as deps
from vela.auth import TenantContext, tenant_filter_yql
from vela.logger import get_logger

logger = get_logger("retrieval")

def _fetch_chunks(query: str, hits: int, k: int, tenant: Optional[TenantContext] = None) -> List[Dict[str, Any]]:
    if not deps.model or not deps.vespa_app or not deps.settings:
        raise RuntimeError("Dependencies not initialized")
    embedding = deps.model.encode(query, convert_to_numpy=True).tolist()
    tenant_filter = tenant_filter_yql(tenant)
    yql = f"select * from sources * where userInput(@query){tenant_filter}"
    body = {
        "yql": yql,
        "query": query,
        "hits": hits,
        "summary": "top_k_chunks",
        "ranking.profile": "default",
        "input.query(embedding)": embedding,
        "input.query(k)": k,
        "presentation.summaryFeatures": True,
    }
    try:
        vespa_response = deps.vespa_app.query(body=body, schema=deps.settings["schema_name"], timeout=5.0)
        status_code = getattr(vespa_response, "status_code", 200)
        resp_json = getattr(vespa_response, "json", {})
        
        errors = resp_json.get("root", {}).get("errors", [])
        if errors:
            logger.warning(f"Vespa query returned errors: {errors}")
            
        hits_data = resp_json.get("root", {}).get("children", []) or []
        if status_code >= 400 and not hits_data:
            detail = resp_json or str(vespa_response)
            raise HTTPException(status_code=status_code, detail=detail)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Vespa request failed: {e}")
        return []
    chunks: List[Dict[str, Any]] = []
    for hit in hits_data:
        fields = hit.get("fields", {}) or {}
        loc = fields.get("loc") or fields.get("id") or ""
        chunk_texts = fields.get("chunks_topk") or []
        hit_score_raw = hit.get("relevance", 0.0)
        try:
            hit_score = float(hit_score_raw)
        except (TypeError, ValueError):
            hit_score = 0.0
        summary_features = hit.get("summaryfeatures") or hit.get("summaryFeatures") or fields.get("summaryfeatures") or {}
        chunk_score_raw = summary_features.get("best_chunk_score", hit_score)
        try:
            chunk_score = float(chunk_score_raw)
        except (TypeError, ValueError):
            chunk_score = hit_score

        for chunk in chunk_texts:
            chunks.append(
                {"loc": loc, "chunk": chunk, "score": chunk_score, "hit_score": hit_score, "source_query": query}
            )
    return chunks

async def fetch_chunks_async(query: str, hits: int, k: int, tenant: Optional[TenantContext] = None) -> List[Dict[str, Any]]:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, partial(_fetch_chunks, query, hits, k, tenant=tenant))

async def fuse_chunks(queries: List[str], hits: int, k: int, tenant: Optional[TenantContext] = None) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    all_chunks: List[Dict[str, Any]] = []
    tasks = [fetch_chunks_async(q, hits=hits, k=k, tenant=tenant) for q in queries]
    results = await asyncio.gather(*tasks)
    for res in results:
        all_chunks.extend(res)

    if not all_chunks:
        return queries, []

    max_context = hits * k
    if max_context <= 0:
        max_context = len(all_chunks)

    aggregated: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for chunk in all_chunks:
        key = (chunk.get("loc", ""), chunk.get("chunk", ""))
        score = float(chunk.get("score", chunk.get("hit_score", 0.0)) or 0.0)
        hit_score = float(chunk.get("hit_score", 0.0) or 0.0)
        source_query = chunk.get("source_query")

        if key not in aggregated:
            aggregated[key] = {
                "loc": key[0],
                "chunk": key[1],
                "score_sum": score,
                "hit_sum": hit_score,
                "count": 1,
                "source_queries": [source_query] if source_query else [],
            }
        else:
            agg = aggregated[key]
            agg["score_sum"] += score
            agg["hit_sum"] += hit_score
            agg["count"] += 1
            if source_query and source_query not in agg["source_queries"]:
                agg["source_queries"].append(source_query)

    fused: List[Dict[str, Any]] = []
    min_relevance_score = 0.15
    for agg in aggregated.values():
        count = max(agg.pop("count", 1), 1)
        score = agg.pop("score_sum", 0.0) / count
        if score >= min_relevance_score:
            agg["score"] = score
            agg["hit_score"] = agg.pop("hit_sum", 0.0) / count
            sources = agg.get("source_queries") or []
            agg["source_query"] = sources[0] if sources else ""
            fused.append(agg)

    fused.sort(key=lambda c: c.get("score", c.get("hit_score", 0.0)), reverse=True)
    fused = fused[:max_context]

    return queries, fused
