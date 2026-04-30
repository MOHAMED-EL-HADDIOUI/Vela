import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, Optional

from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from vela import dependencies as deps
from vela.auth import load_users, warn_if_auth_disabled
from vela.cache import SemanticCache
from vela.crawl_state import CrawlStateStore
from vela.logger import get_logger
from vela.observability import setup_observability
from vela.utils import (
    DEFAULT_EMBEDDING_MODEL,
    get_vespa_tls_config,
    is_vespa_cloud,
    make_vespa_client,
    resolve_vespa_cloud_mtls_paths,
    resolve_vespa_port,
)

from sentence_transformers import SentenceTransformer

DEFAULT_ENDPOINT = "http://localhost:8080"
DEFAULT_RANKING = "default"
DEFAULT_SUMMARY = "top_k_chunks"
DEFAULT_LLM_MODEL = "openai/gpt-4o-mini"

try:
    from slowapi import Limiter
    from slowapi.errors import RateLimitExceeded
    from slowapi.util import get_remote_address

    limiter = Limiter(key_func=get_remote_address, default_limits=["60/minute"])
    _rate_limit_available = True
except ImportError:
    limiter = None
    _rate_limit_available = False

class ChatRequest(BaseModel):
    message: str = Field(..., description="User message")
    history: list = Field(default_factory=list, description="Previous conversation messages")
    hits: int = Field(5, description="Number of Vespa hits to retrieve")
    k: int = Field(3, description="Top-k chunks per hit to keep")
    query_k: int = Field(3, ge=0, description="Number of alternate search queries to generate with the LLM")
    model: Optional[str] = Field(None, description="OpenRouter model id")
    temperature: float = Field(0.3, description="LLM temperature")

def _resolve_mtls_paths(vespa_url: str, project_folder: Optional[str]):
    cert_env = (os.getenv("VESPA_CLIENT_CERT") or "").strip() or None
    key_env = (os.getenv("VESPA_CLIENT_KEY") or "").strip() or None

    if not is_vespa_cloud(vespa_url):
        return cert_env, key_env

    if cert_env or key_env:
        return cert_env, key_env

    if not project_folder:
        raise RuntimeError("Vespa Cloud mTLS credentials not found.")

    cert_path, key_path = resolve_vespa_cloud_mtls_paths(project_folder)
    if cert_path.exists() and key_path.exists():
        return str(cert_path), str(key_path)

    raise RuntimeError("Vespa Cloud mTLS credentials not found.")

def _load_settings():
    from vela.config import Config
    config_path = os.getenv("VELA_CONFIG")
    vespa_url = (os.getenv("VESPA_URL") or "").strip() or "http://localhost"
    vespa_port = resolve_vespa_port(vespa_url)

    if config_path and Path(config_path).exists():
        cfg = Config.from_yaml(config_path)
        rag_params = cfg.rag_params or {}
        return {
            "app_package_name": cfg.get_app_package_name(),
            "schema_name": cfg.get_schema_name(),
            "embedding_model": rag_params.get("embedding_model", DEFAULT_EMBEDDING_MODEL),
            "vespa_url": vespa_url,
            "vespa_port": vespa_port,
        }

    return {
        "app_package_name": None,
        "schema_name": os.getenv("VESPA_SCHEMA", "velawebrag"),
        "embedding_model": os.getenv("EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL),
        "vespa_url": vespa_url,
        "vespa_port": vespa_port,
    }

@asynccontextmanager
async def lifespan(app: FastAPI):
    deps.settings = _load_settings()
    deps.model = SentenceTransformer(deps.settings["embedding_model"])
    
    _cert, _key = _resolve_mtls_paths(deps.settings["vespa_url"], deps.settings.get("app_package_name"))
    _, _, _ca, _verify = get_vespa_tls_config()
    
    deps.vespa_app = make_vespa_client(
        deps.settings["vespa_url"],
        deps.settings["vespa_port"],
        _cert,
        _key,
        _ca,
        _verify,
    )
    
    deps.semantic_cache = SemanticCache()
    deps.users = load_users()
    deps.crawl_store = CrawlStateStore()
    warn_if_auth_disabled()
    
    if _rate_limit_available and limiter is not None:
        app.state.limiter = limiter
        
    yield

logger = get_logger("api")
app = FastAPI(title="Vela API", version="0.2.0", lifespan=lifespan)
setup_observability(app)

base_dir = Path(__file__).parent
templates = Jinja2Templates(directory=str(base_dir / "templates"))
app.mount("/static", StaticFiles(directory=str(base_dir / "static")), name="static")

if _rate_limit_available and limiter is not None:
    @app.exception_handler(RateLimitExceeded)
    async def _rate_limit_handler(request: Request, exc: RateLimitExceeded):
        return StreamingResponse(
            content=json.dumps({"detail": "Rate limit exceeded. Please slow down."}),
            status_code=429,
            media_type="application/json",
            headers={"Retry-After": str(exc.detail)},
        )

# Include routers
from vela.routes import admin, auth, chat, search, ui

app.include_router(admin.router)
app.include_router(auth.router)
app.include_router(chat.router)
app.include_router(search.router)
app.include_router(ui.router)

@app.get("/", response_class=HTMLResponse)
async def get_chat_ui(request: Request):
    return templates.TemplateResponse("chat.html", {"request": request})
