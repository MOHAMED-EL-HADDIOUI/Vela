from typing import Any, Dict, Optional
from sentence_transformers import SentenceTransformer
from vela.cache import SemanticCache
from vela.crawl_state import CrawlStateStore

settings: Optional[Dict[str, Any]] = None
model: Optional[SentenceTransformer] = None
vespa_app: Any = None
semantic_cache: Optional[SemanticCache] = None
users: Optional[Dict[str, Any]] = None
crawl_store: Optional[CrawlStateStore] = None
