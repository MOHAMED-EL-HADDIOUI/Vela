from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException

from vela import dependencies as deps
from vela.auth import TenantContext, get_current_tenant
from vela.observability import deep_health_check

router = APIRouter()

def _deep_find_numeric_field(obj: Any, key: str) -> Optional[float]:
    if isinstance(obj, dict):
        if key in obj:
            value = obj.get(key)
            if isinstance(value, (int, float)):
                return float(value)
            if isinstance(value, str):
                try: return float(value)
                except ValueError: return None
        for v in obj.values():
            found = _deep_find_numeric_field(v, key)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = _deep_find_numeric_field(item, key)
            if found is not None:
                return found
    return None

@router.get("/health")
async def health_check() -> Dict[str, object]:
    if not deps.vespa_app or not deps.semantic_cache:
        return {"status": "starting"}
    return await deep_health_check(deps.vespa_app, deps.semantic_cache)

@router.get("/stats")
async def stats() -> Dict[str, Any]:
    from vela.logger import get_logger
    logger = get_logger("admin")
    
    doc_count = None
    chunk_count = None

    try:
        res = deps.vespa_app.query(
            body={"yql": "select * from sources * where true", "hits": 0},
            schema=deps.settings["schema_name"],
        )
        total = res.json.get("root", {}).get("fields", {}).get("totalCount")
        if isinstance(total, int):
            doc_count = total
        elif isinstance(total, str) and total.isdigit():
            doc_count = int(total)
    except Exception as e:
        logger.warning(f"Failed to fetch Vespa doc count: {e}")

    try:
        yql = "select * from sources * where true | all(group(1) each(output(count(), sum(chunk_count))))"
        res = deps.vespa_app.query(
            body={"yql": yql, "hits": 0},
            schema=deps.settings["schema_name"],
        )
        sum_value = _deep_find_numeric_field(res.json, "sum(chunk_count)")
        if sum_value is None:
            sum_value = _deep_find_numeric_field(res.json, "sum(chunk_count())")
        if sum_value is not None:
            chunk_count = int(sum_value)
    except Exception as e:
        logger.warning(f"Failed to fetch Vespa chunk count: {e}")

    return {
        "schema": deps.settings["schema_name"],
        "documents": doc_count,
        "chunks": chunk_count,
    }

@router.get("/cache/stats")
async def cache_stats(tenant: Optional[TenantContext] = Depends(get_current_tenant)) -> Dict[str, object]:
    stats = deps.semantic_cache.stats()
    stats["size"] = await deps.semantic_cache.size()
    return stats

@router.delete("/cache/flush")
async def cache_flush(tenant: Optional[TenantContext] = Depends(get_current_tenant)) -> Dict[str, object]:
    tenant_id = tenant.tenant_id if tenant else None
    if tenant is not None and "admin" not in tenant.roles:
        raise HTTPException(status_code=403, detail="Admin role required")
    deleted = await deps.semantic_cache.flush(tenant_id=tenant_id)
    return {"deleted": deleted}

@router.get("/crawl/status")
async def crawl_status(tenant: Optional[TenantContext] = Depends(get_current_tenant)) -> Dict[str, object]:
    counts = deps.crawl_store.get_status_counts()
    last_run = deps.crawl_store.get_last_run()
    return {"counts": counts, "last_run": last_run}
