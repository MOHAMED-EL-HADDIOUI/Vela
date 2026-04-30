import json
import os
import time
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Request
from vela import dependencies as deps
from vela.auth import TenantContext, get_current_tenant
from vela.observability import SpanContext, inc_cache_hits, inc_queries, observe_llm_latency
from vela.services.retrieval import fuse_chunks
from vela.services.llm import call_openrouter, prepare_queries, prepare_queries_stream, openrouter_stream
from vela.api import ChatRequest, DEFAULT_LLM_MODEL

router = APIRouter()

@router.post("/chat")
async def chat(
    request: Request,
    req: ChatRequest,
    tenant: Optional[TenantContext] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    with SpanContext("chat") as span:
        inc_queries()
        
        embedding = deps.model.encode(req.message, convert_to_numpy=True).tolist()
        tenant_id = tenant.tenant_id if tenant else None
        cached = await deps.semantic_cache.get(embedding, tenant_id=tenant_id)
        if cached is not None:
            inc_cache_hits()
            span.set_attribute("cache_hit", True)
            return {"answer": cached["answer"], "chunks": cached.get("chunks", []), "queries": [], "cached": True}
        
        model_id = req.model or os.getenv("OPENROUTER_MODEL") or DEFAULT_LLM_MODEL
        queries, chunks = await fuse_chunks(
            await prepare_queries(req.message, model_id, req.query_k, hits=req.hits, k=req.k, tenant=tenant),
            hits=req.hits,
            k=req.k,
            tenant=tenant,
        )
        if not chunks:
            return {"answer": "No relevant context found.", "chunks": []}
            
        t0 = time.monotonic()
        answer = await call_openrouter(chunks, req.message, model_id, req.temperature)
        observe_llm_latency(time.monotonic() - t0)
        
        await deps.semantic_cache.put(embedding, {"answer": answer, "chunks": chunks}, tenant_id=tenant_id)
        return {"answer": answer, "chunks": chunks, "queries": queries}

@router.post("/chat/stream")
async def chat_stream(
    request: Request,
    req: ChatRequest,
    tenant: Optional[TenantContext] = Depends(get_current_tenant),
):
    from fastapi.responses import StreamingResponse
    
    with SpanContext("chat_stream") as span:
        inc_queries()
        model_id = req.model or os.getenv("OPENROUTER_MODEL") or DEFAULT_LLM_MODEL

    async def event_stream():
        try:
            yield f"data: {json.dumps({'type': 'status', 'payload': 'Generating search queries...'})}\n\n"

            queries = []
            async for event_type, payload in prepare_queries_stream(
                req.message, model_id, req.query_k, hits=req.hits, k=req.k, tenant=tenant,
            ):
                if event_type == "thinking":
                    yield f"data: {json.dumps({'type': 'thinking', 'content': payload})}\n\n"
                elif event_type == "result":
                    queries = payload

            yield f"data: {json.dumps({'type': 'queries', 'payload': queries})}\n\n"
            yield f"data: {json.dumps({'type': 'status', 'payload': 'Retrieving context from Vespa...'})}\n\n"
            queries, chunks = await fuse_chunks(queries, hits=req.hits, k=req.k, tenant=tenant)
            yield f"data: {json.dumps({'type': 'chunks', 'payload': chunks})}\n\n"
            
            embedding = deps.model.encode(req.message, convert_to_numpy=True).tolist()
            tenant_id = tenant.tenant_id if tenant else None
            cached = await deps.semantic_cache.get(embedding, tenant_id=tenant_id)
            if cached is not None:
                inc_cache_hits()
                yield f"data: {json.dumps({'type': 'chunks', 'chunks': cached.get('chunks', [])})}\n\n"
                yield f"data: {json.dumps({'type': 'token', 'content': cached['answer']})}\n\n"
                yield "data: [DONE]\n\n"
                return
                
            if not chunks:
                yield f"data: {json.dumps({'type': 'token', 'content': 'No relevant context found.'})}\n\n"
                yield "data: [DONE]\n\n"
                return
            yield f"data: {json.dumps({'type': 'status', 'payload': 'Generating answer...'})}\n\n"
            
            t0 = time.monotonic()
            full_answer = ""
            async for evt, content in openrouter_stream(
                chunks, req.message, model_id, history=req.history, temperature=req.temperature
            ):
                if evt == "thinking":
                    yield f"data: {json.dumps({'type': 'thinking', 'content': content})}\n\n"
                elif evt == "token":
                    full_answer += content
                    yield f"data: {json.dumps({'type': 'token', 'content': content})}\n\n"
                    
            observe_llm_latency(time.monotonic() - t0)
            await deps.semantic_cache.put(embedding, {"answer": full_answer, "chunks": chunks}, tenant_id=tenant_id)
        except Exception as e:
            yield f"data: {json.dumps({'type': 'error', 'content': str(e)})}\n\n"
        finally:
            yield "data: [DONE]\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")
