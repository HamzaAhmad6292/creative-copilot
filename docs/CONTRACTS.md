# Internal contracts

## Python modules

`backend.config.Settings`: dataclass with `data_dir: Path`, `provider: str` (`gemini`/`demo`), `gemini_api_key: str`, `gemini_model: str`, `reference_date: date`, `max_upload_bytes: int`, `input_cost_per_million: float`, `output_cost_per_million: float`. `Settings.from_env()` loads .env.

`backend.store.Store(data_dir: Path)` initializes schema. All methods use short-lived SQLite connections with WAL and busy timeout. `db_path` property. Methods:
- `create_conversation() -> dict` (`id`, `title`, `created_at`)
- `list_conversations() -> list[dict]`
- `get_conversation(id) -> dict | None`
- `messages(conversation_id) -> list[dict]`
- `add_message(conversation_id, role, content, **extra) -> dict` (extra persisted JSON, including citations, ads, trace_id)
- `query_ads(metric='roas', limit=5, start=None, end=None, ad_ids=None, ascending=False, campaign=None, format=None) -> list[dict]`; dates ISO strings, start inclusive/end exclusive. Metric allowlist roas/ctr/cpp/spend/revenue/purchases. Rows include all base fields and roas/ctr/cpp. CTR is a fraction, not percent. Null denominators excluded when ranking that metric.
- `ad_summary() -> dict` (count, spend, revenue, impressions, clicks, purchases, roas, ctr, cpp)
- `create_upload(conversation_id, filename, content: bytes) -> dict`; validate size/type in API, UUID storage names; returned status queued.
- `list_uploads(conversation_id) -> list[dict]`, `get_upload(id) -> dict | None`
- `process_next_upload() -> bool`; recover `processing` on Store startup; worker calls in thread. Trace processing. PDF/text -> chunks.
- `search_chunks(conversation_id, query, limit=8) -> list[dict]`; returns `id`, `upload_id`, `filename`, `page` (nullable), `line_start`, `line_end`, `text`, `label` (human-readable citation location). Conversation scoped, ready uploads only.
- `all_chunks(conversation_id, limit=100) -> list[dict]` same shape, used for short guide coverage.
- `trace_span(conversation_id, trace_id, name, kind, inputs, parent_id=None)` context manager yields object with `output(value)`, `usage(input_tokens, output_tokens, cost_usd)`; records exceptions, OpenTelemetry span, latency. `kind` = turn/upload/node/tool/llm.
- `list_traces(conversation_id) -> list[dict]` root spans with totals; `get_trace(trace_id) -> dict` (`trace_id`, `spans`, `cost_usd`, `input_tokens`, `output_tokens`, `latency_ms`). Spans have id, parent_id, name, kind, inputs, outputs, error, latency_ms, input_tokens, output_tokens, cost_usd.

`backend.agent.Copilot(settings, store)` exposes `chat(conversation_id, message) -> dict` and `close()`. Return `{message: assistant_message_dict, trace_id, ads: [], citations: [], cost_usd}`. It writes messages via Store. A global graph lock serializes local model turns. Checkpoints at `data_dir/checkpoints.sqlite`. Use `conversation_id` for thread_id. Real provider failures must be visible, never silently fall back to demo.

## HTTP API (frontend contract)

- `GET /api/health` -> `{status:'ok', provider, model, configured: bool, reference_date: ISO, mode: 'live'|'demo', ads: summary}`
- `GET /api/conversations` -> array; `POST /api/conversations` -> conversation
- `GET /api/conversations/{id}/messages` -> array, each `{id, role, content, created_at, citations?: [], ads?: [], trace_id?: string}`
- `POST /api/conversations/{id}/chat` JSON `{message: string}` -> Copilot result; non-2xx JSON `{detail: string}` errors
- `GET /api/conversations/{id}/uploads` -> array; `POST` multipart `file` -> upload, 202
- `GET /api/uploads/{id}` -> upload with status queued/processing/ready/failed, error, filename, chunks_count
- `GET /api/conversations/{id}/traces` -> root trace array
- `GET /api/traces/{id}` -> trace detail
- `GET /api/ads` -> array of all seeded ads

Citations in assistant results: `{id, filename, label, text, page, line_start, line_end, upload_id}`. Numeric data returned separately as `ads` lets the UI display exact calculated values, even when prose is abbreviated. Keep rendering text safe; no raw model HTML.
