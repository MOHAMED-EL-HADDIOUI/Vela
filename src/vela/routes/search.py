from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from vela import dependencies as deps
from vela.auth import TenantContext, get_current_tenant, tenant_filter_yql
from vela.observability import inc_queries
from vela.api import DEFAULT_SUMMARY, DEFAULT_RANKING

router = APIRouter()

class SearchRequest(BaseModel):
    query: str = Field(..., description="User query string")
    hits: int = Field(10, description="Number of Vespa hits to return")
    k: int = Field(3, description="Top-k chunks to keep per hit")
    ranking: Optional[str] = Field(None, description="Ranking profile to use")
    summary: Optional[str] = Field(None, description="Document summary to request")

@router.post("/search")
async def search(req: SearchRequest, tenant: Optional[TenantContext] = Depends(get_current_tenant)) -> Dict[str, Any]:
    inc_queries()
    if not deps.model or not deps.vespa_app or not deps.settings:
        raise HTTPException(status_code=500, detail="Not initialized")
        
    embedding = deps.model.encode(req.query, convert_to_numpy=True).tolist()
    tenant_filter = tenant_filter_yql(tenant)
    yql = f"select * from sources * where userInput(@query){tenant_filter}"

    body = {
        "yql": yql,
        "query": req.query,
        "hits": req.hits,
        "summary": req.summary or DEFAULT_SUMMARY,
        "ranking.profile": req.ranking or DEFAULT_RANKING,
        "input.query(embedding)": embedding,
        "input.query(k)": req.k,
    }

    import asyncio
    from functools import partial
    loop = asyncio.get_running_loop()
    vespa_response = await loop.run_in_executor(
        None, partial(deps.vespa_app.query, body=body, schema=deps.settings["schema_name"])
    )

    status_code = getattr(vespa_response, "status_code", 200)
    if status_code >= 400:
        detail = getattr(vespa_response, "json", vespa_response)
        raise HTTPException(status_code=status_code, detail=detail)

    return vespa_response.json
