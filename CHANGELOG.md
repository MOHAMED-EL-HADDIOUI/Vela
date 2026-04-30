# Changelog

All notable changes to Vela will be documented in this file.

## [0.2.0] — 2026-04-29

### 🔄 Rebranded
- Project renamed from **NyRAG** to **Vela** ("Navigate your knowledge.")
- Package: `nyrag` → `vela`, CLI command: `nyrag` → `vela`
- All environment variables: `NYRAG_*` → `VELA_*`
- Config keys: `nyrag` prefixes → `vela` prefixes
- Vespa schema names: `nyrag*` → `vela*`

### ✨ Added
- **Incremental crawling** (`--incremental`): SQLite-backed content hashing skips unchanged pages, re-feeds updated content
- **Semantic cache**: Redis-backed query cache with cosine similarity matching (threshold 0.97)
- **Multi-tenant auth**: JWT-based authentication with per-tenant Vespa namespace isolation
- **Observability**: OpenTelemetry tracing, Prometheus metrics (`/metrics`), structured request logging, deep health checks (`/health`)
- **Premium Chat UI**: Sidebar conversations, source citations panel, dark/light theme, settings modal, fully responsive
- **Evaluation framework**: `vela eval` CLI with precision@k, LLM-as-judge faithfulness, latency percentiles, history tracking

### New endpoints
- `POST /auth/token` — JWT token issuance
- `GET /health` — deep dependency health check
- `GET /cache/stats` — cache hit/miss statistics
- `DELETE /cache/flush` — flush semantic cache
- `GET /crawl/status` — incremental crawl status
- `GET /eval/results` — evaluation run history
- `GET /dashboard` — evaluation dashboard with charts
- `GET /metrics` — Prometheus metrics

### Migration guide from NyRAG 0.0.x
1. Rename `nyrag` → `vela` in all imports
2. Update environment variables: `NYRAG_LOCAL` → `VELA_LOCAL`, `NYRAG_CONFIG` → `VELA_CONFIG`, etc.
3. Update config file references: `nyrag --config` → `vela --config`
4. Existing Vespa schemas with `nyrag*` names will continue to work — new deployments use `vela*` prefix
5. Install new dependencies: `pip install -U vela` or `uv pip install -U vela`

## [0.0.7] — Previous release (as NyRAG)
- Initial release with web crawling, document processing, Vespa hybrid search, and chat UI
