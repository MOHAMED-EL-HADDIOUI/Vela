from typing import Dict, List, Optional
from pydantic import BaseModel, Field

class SearchRequest(BaseModel):
    query: str = Field(..., description="User query string")
    hits: int = Field(10, description="Number of Vespa hits to return")
    k: int = Field(3, description="Top-k chunks to keep per hit")
    ranking: Optional[str] = Field(None, description="Ranking profile to use (defaults to schema default)")
    summary: Optional[str] = Field(None, description="Document summary to request (defaults to top_k_chunks)")

class ChatRequest(BaseModel):
    message: str = Field(..., description="User message")
    history: List[Dict[str, str]] = Field(
        default_factory=list,
        description="Previous conversation messages as list of {role, content} dicts",
    )
    hits: int = Field(10, description="Max documents to retrieve per query")
    k: int = Field(3, description="Top-k chunks to keep per retrieved document")
    query_k: int = Field(
        2,
        description="Number of augmented queries to generate. 0 disables augmentation.",
    )
    model: Optional[str] = Field(
        None, description="OpenRouter model ID. Defaults to OPENROUTER_MODEL env var."
    )
    temperature: float = Field(0.3, description="LLM temperature")
