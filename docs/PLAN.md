# Creative Copilot implementation plan

## Scope and assumptions

The supplied assignment is the source of requirements. Deliver all six required features before optional features. Build locally in this workspace. Do not publish a partial frontend backed by an inaccessible local API. Deployment and video ingestion are deferred until the required workflow passes verification. Use Gemini as requested. A real API key is an external prerequisite; never claim live model verification from offline tests.

## Architecture

- Python FastAPI serves the API and the built React/TypeScript UI from one origin.
- LangGraph orchestrates structured planning, safe ad queries, uploaded-document retrieval, and grounded synthesis. SQLite checkpoints retain context and selected ad IDs after restart.
- SQLite holds deterministic synthetic ads, conversations, upload jobs, document chunks, messages, and trace spans. No database server is needed. Use bound values and allowlisted metrics; the model never executes raw SQL.
- A durable upload queue is polled by a background worker. Startup requeues interrupted jobs. PDF pages and text line ranges are preserved for citations. Retrieval uses local lexical search, avoiding embedding service prerequisites.
- Gemini calls are server-side. An explicit offline demo adapter enables reproducible integration tests without pretending to be a live LLM.
- Trace records include parent IDs, conversation IDs, inputs/outputs, errors, timing, tokens, and estimated cost. The UI exposes traces for debugging. Use OpenTelemetry spans alongside local persisted records.
- Single-process local app is the deployment model for SQLite and the upload worker. Authentication/multi-tenant isolation is outside initial scope; bind localhost by default.

## Prerequisite gate (before feature implementation)

1. Read the entire assignment and inspect the workspace.
2. Confirm Python, Node, npm, Git availability; create an isolated Python environment.
3. Install backend dependencies and verify imports; initialize and install the frontend toolchain.
4. Record API and module contracts before parallel implementation.
5. Create `.env.example` and ignored local `.env`. Gemini live checks require the user's key.

## Implementation sequence

1. Storage schema, reproducible seed of 40+ ads spanning October/November/December 2026; metric calculations and date boundaries.
2. Durable ingestion, page/line citations, bounded and validated files, retrieval and failure states.
3. LangGraph planning/query/retrieval/synthesis with persistent selected-ad context and trace spans.
4. API validation, background worker lifecycle, static frontend serving and visible provider configuration status.
5. UI: upload/status, chat/history, numeric result table, source excerpts and trace inspection.
6. Ten-case evaluation runner, backend integration tests, browser workflow, build and setup verification.
7. README, architecture diagram, costs/trade-offs/limitations, submission and recording checklist.

## Acceptance and verification

- Upload PDF and text asynchronously; observe queued/processing/ready or actionable failure. Restart during processing recovers work.
- Ask about brand rules; each source reference resolves to a stored excerpt and page or line location.
- Last month means previous calendar month relative to an explicit reference date (default current date). Query top five ROAS/CTR with SQL-calculated metrics; zero denominators yield null.
- Ask “of those five” and calculate lowest CPP from the persisted selected IDs, including after app restart.
- Ask a question absent from the guide; answer with insufficient evidence rather than invented policy.
- Combined queries provide both calculated ad data and uploaded source citations.
- Every turn and upload has a trace; inspect node/tool/model spans and estimated cost. Errors must be recorded too.
- Reject unsupported, oversized, malformed, encrypted or textless uploads cleanly. Prevent path traversal.
- Run ten evaluations, backend tests, TypeScript checks and production UI build, then browser upload/chat/trace checks at desktop and narrow widths.
- Live Gemini route, synthesis, citations and provider usage checks are a separate gate requiring a key. Test failures must be fixed or explicitly reported.

## Deferred features

Video, MCP tools, multi-user auth, public deployment and streaming are optional. No need to add services merely to increase stack complexity.
