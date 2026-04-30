import json
import os
from typing import Any, AsyncGenerator, Dict, List, Optional, Set, Tuple

from fastapi import HTTPException
from openai import AsyncOpenAI
from vela.auth import TenantContext
from vela.logger import get_logger
from vela.services.retrieval import fetch_chunks_async

logger = get_logger("llm")

def get_openrouter_client() -> AsyncOpenAI:
    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        raise HTTPException(status_code=500, detail="OPENROUTER_API_KEY not set")
    base_url = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    default_headers = {}
    referer = os.getenv("OPENROUTER_REFERRER")
    if referer:
        default_headers["HTTP-Referer"] = referer
    title = os.getenv("OPENROUTER_TITLE")
    if title:
        default_headers["X-Title"] = title
    return AsyncOpenAI(base_url=base_url, api_key=api_key, default_headers=default_headers or None)

def extract_message_text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, dict) and "text" in content:
        return str(content.get("text", ""))
    if hasattr(content, "text"):
        return str(getattr(content, "text", ""))
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        texts: List[str] = []
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                texts.append(str(part.get("text", "")))
            elif hasattr(part, "text"):
                texts.append(str(getattr(part, "text", "")))
            elif isinstance(part, str):
                texts.append(part)
        return "\n".join([t for t in texts if t])
    return str(content)

async def generate_search_queries_stream(
    user_message: str,
    model_id: str,
    num_queries: int,
    hits: int,
    k: int,
    history: Optional[List[Dict[str, str]]] = None,
    tenant: Optional[TenantContext] = None,
) -> AsyncGenerator[Tuple[str, Any], None]:
    if num_queries <= 0:
        yield "result", []
        return

    grounding_chunks = (await fetch_chunks_async(user_message, hits=hits, k=k, tenant=tenant))[:5]
    grounding_text = "\n".join(f"- [{c.get('loc','')}] {c.get('chunk','')}" for c in grounding_chunks)

    system_prompt = (
        "You generate concise, to-the-point search queries that help retrieve"
        " factual context for answering the user."
        " Do not change the meaning of the question."
        " Do not introduce any new information, words, concepts, or ideas."
        " Prefer to reuse the provided context to stay on-topic."
        "Return only valid JSON."
    )

    conversation_context = ""
    if history:
        conversation_context = "Previous conversation:\n"
        for msg in history[-4:]:
            role = msg.get("role", "unknown")
            content = msg.get("content", "")[:200]
            conversation_context += f"{role}: {content}\n"
        conversation_context += "\n"

    user_prompt = (
        f"{conversation_context}"
        f"Create {num_queries} diverse, specific search queries (max 12 words each)"
        f' that would retrieve evidence to answer:\n"{user_message}".\n'
        f"Grounding context:\n{grounding_text or '(no context found)'}\n"
        'Respond as a JSON object like {"queries": ["query 1", "query 2"]}.'
    )

    full_content = ""
    try:
        client = get_openrouter_client()
        stream = await client.chat.completions.create(
            model=model_id,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            response_format={"type": "json_object"},
            stream=True,
            extra_body={"reasoning": {"enabled": True}},
        )

        async for chunk in stream:
            choice = chunk.choices[0]
            delta = choice.delta
            reasoning = getattr(delta, "reasoning", None)
            reasoning_text = extract_message_text(reasoning)
            if reasoning_text:
                yield "thinking", reasoning_text

            content_piece = extract_message_text(getattr(delta, "content", None))
            if content_piece:
                full_content += content_piece
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    queries: List[str] = []
    try:
        parsed = json.loads(full_content)
        candidates = parsed.get("queries") if isinstance(parsed, dict) else parsed
        if isinstance(candidates, list):
            queries = [str(q).strip() for q in candidates if str(q).strip()]
    except Exception:
        queries = []

    if not queries:
        for line in full_content.splitlines():
            candidate = line.strip(" -•\t")
            if candidate:
                queries.append(candidate)

    cleaned: List[str] = []
    seen: Set[str] = set()
    for q in queries:
        q_norm = q.strip()
        key = q_norm.lower()
        if q_norm and key not in seen:
            cleaned.append(q_norm)
            seen.add(key)
        if len(cleaned) >= num_queries:
            break
    yield "result", cleaned

async def prepare_queries_stream(
    user_message: str,
    model_id: str,
    query_k: int,
    hits: int,
    k: int,
    history: Optional[List[Dict[str, str]]] = None,
    tenant: Optional[TenantContext] = None,
) -> AsyncGenerator[Tuple[str, Any], None]:
    enhanced = []
    async for event_type, payload in generate_search_queries_stream(
        user_message, model_id, query_k, hits=hits, k=k, history=history, tenant=tenant
    ):
        if event_type == "thinking":
            yield "thinking", payload
        elif event_type == "result":
            enhanced = payload

    queries = [user_message] + enhanced
    deduped: List[str] = []
    seen: Set[str] = set()
    for q in queries:
        q_norm = q.strip()
        key = q_norm.lower()
        if q_norm and key not in seen:
            deduped.append(q_norm)
            seen.add(key)
    yield "result", deduped

async def prepare_queries(
    user_message: str, model_id: str, query_k: int, hits: int, k: int, tenant: Optional[TenantContext] = None
) -> List[str]:
    queries = []
    async for event_type, payload in prepare_queries_stream(
        user_message, model_id, query_k, hits, k, tenant=tenant
    ):
        if event_type == "result":
            queries = payload
    return queries

async def call_openrouter(context: List[Dict[str, str]], user_message: str, model_id: str, temperature: float = 0.3) -> str:
    system_prompt = (
        "You are an expert AI assistant. Answer the user's question accurately using only the provided context. "
        "Provide elaborate and informative answers where possible. "
        "If the context is insufficient to answer the question, clearly state that you don't know."
    )
    context_text = "\n\n".join([f"[{c.get('loc','')}] {c.get('chunk','')}" for c in context])
    if len(context_text) > 32000:
        context_text = context_text[:32000] + "\n\n[Context truncated due to length limits]"
        
    messages = [
        {"role": "system", "content": system_prompt},
        {
            "role": "user",
            "content": f"Grounding context:\n{context_text}\n\nQuestion: {user_message}",
        },
    ]

    try:
        client = get_openrouter_client()
        resp = await client.chat.completions.create(
            model=model_id,
            messages=messages,
            temperature=temperature,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    return extract_message_text(resp.choices[0].message.content)

async def openrouter_stream(
    context: List[Dict[str, str]],
    user_message: str,
    model_id: str,
    history: Optional[List[Dict[str, str]]] = None,
    temperature: float = 0.3,
) -> AsyncGenerator[Tuple[str, str], None]:
    system_prompt = (
        "You are an expert AI assistant. Answer the user's question accurately using only the provided context. "
        "Provide elaborate and informative answers where possible. "
        "If the context is insufficient to answer the question, clearly state that you don't know."
    )
    context_text = "\n\n".join([f"[{c.get('loc','')}] {c.get('chunk','')}" for c in context])
    if len(context_text) > 32000:
        context_text = context_text[:32000] + "\n\n[Context truncated due to length limits]"

    messages = [{"role": "system", "content": system_prompt}]
    if history:
        messages.extend(history)
    messages.append(
        {
            "role": "user",
            "content": f"Grounding context:\n{context_text}\n\nQuestion: {user_message}",
        }
    )

    try:
        client = get_openrouter_client()
        stream = await client.chat.completions.create(
            model=model_id,
            messages=messages,
            stream=True,
            temperature=temperature,
        )

        async for chunk in stream:
            choice = chunk.choices[0]
            delta = choice.delta
            reasoning = extract_message_text(getattr(delta, "reasoning", None))
            if reasoning:
                yield "thinking", reasoning

            content_piece = extract_message_text(getattr(delta, "content", None))
            if content_piece:
                yield "token", content_piece
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
