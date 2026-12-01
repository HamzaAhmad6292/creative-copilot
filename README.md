# Creative Copilot

A Python/LangGraph chat assistant that combines calculated ad performance with evidence from uploaded PDF and text documents. It keeps conversations across restarts, processes uploads in a durable background queue, and exposes the evidence, model usage and execution trace behind each answer.

## Start locally

Prerequisites: Python 3.11+ and a supported Node.js version with npm (22.x from 22.12, 24.x, or 26+). The verified environment used Python 3.14.4 and Node 24.15 on Windows. No database account, Docker installation, embedding service or external tracing account is required.

From this directory:

```powershell
python scripts/start.py
```

On Windows, use `py scripts/start.py` if the `python` command opens the Microsoft Store alias. In this prepared workspace, `.\.venv\Scripts\python.exe scripts/start.py` also works directly.

The launcher creates an isolated `.venv`, installs pinned dependencies, installs/builds the UI when needed, creates a local `.env` if absent, seeds the database, starts the upload worker and serves everything at **http://127.0.0.1:8000**. API documentation: **http://127.0.0.1:8000/docs**. Ctrl+C stops the server. `--port 8001` changes the port.

For a new checkout, copy `.env.example` to `.env` (or let the launcher create it), add your own `GEMINI_API_KEY`, then start/restart. Keys stay on the server and `.env` is ignored. `GEMINI_MODEL` is configurable; the default is `gemini-3.1-flash-lite`, which responded with the supplied key during development. Model availability and quota depend on the provider. Authentication, quota, timeout and model failures remain visible; the app never silently substitutes demo answers.

For a reproducible offline demonstration:

```powershell
python scripts/start.py --demo
```

Demo mode executes the same graph, persistence, database tools, document pipeline, UI and tracing, using an explicitly labelled deterministic adapter in place of model calls. It is useful for tests and does **not** establish live model quality.

### Vercel temporary preview

For the proposed Vercel multi-service **temporary preview**, see [Vercel setup](docs/VERCEL.md). That preview uses `/tmp` and can lose conversations/uploads across instances or restarts; it does not replace the durable local run described here.

### Container alternative

```sh
cp .env.example .env
# Set GEMINI_API_KEY in .env
docker compose up --build
```

The named volume preserves data. Use one application process/worker with this SQLite design. The container runs as a non-root user and Compose binds the published port to localhost. Docker was not installed in the development environment, so the container recipe has not been executed here; the native one-command launcher is the verified path.

## Try the required workflow

1. Start a conversation and upload `samples/brand-guide.txt`. Wait for **Ready**. PDF support preserves page locations; text support preserves line ranges.
2. Ask: “What are the main rules in the brand guide I uploaded?” Expand the sources to read the actual supporting text.
3. Ask: “Which five ads had the best ROAS last month?” The table contains SQL-calculated metrics.
4. Ask: “Of those five, which had the lowest cost per purchase?” Stop and restart the server before asking this to demonstrate persistence.
5. Ask: “Do the hooks of our five ads with the highest CTR follow the brand guide? Point to the rules they break.”
6. Ask: “What does the brand guide say about discounts?” The sample guide deliberately does not specify a discount policy.
7. Open **View traces**, select a chat/upload trace, and expand a span to inspect its inputs, outputs, latency, tokens, estimated cost or error.

The checked-in example reference date is **2026-12-02**, so “last month” means **2026-11-01 inclusive to 2026-12-01 exclusive**. Clear `COPILOT_REFERENCE_DATE` to use the current date. The 48 synthetic ads span October through December 2026; the default makes the examples reproducible even when reviewed later. Dates represent ad launch dates because the supplied schema has no daily performance table. Financial values are PKR. ROAS = revenue / spend; CTR = clicks / impressions; CPP = spend / purchases. Zero denominators produce null, and undefined ratios are excluded from that metric's ranking. Ties sort by ad ID.

## Architecture

```mermaid
flowchart TD
    UI[React + TypeScript UI] --> API[FastAPI, same origin]
    API --> G[LangGraph]
    G --> P[Structured Gemini planner]
    P --> Q[Allowlisted ad query tool]
    P --> R[Conversation-scoped document retrieval]
    Q --> A[Grounded answer synthesis]
    R --> A
    P --> A
    A --> UI
    G <--> CP[(SQLite LangGraph checkpoints)]
    Q --> DB[(SQLite ads / messages / chunks / traces)]
    R --> DB
    API --> J[Durable upload job]
    J --> W[Background worker: extract, chunk, index]
    W --> DB
    G --> T[OpenTelemetry spans + SQLite trace records]
    W --> T
```

The graph branches to the ad tool, document tool, both, or a direct answer according to a structured plan. Each tool accepts constrained parameters rather than model-authored SQL. Database values are bound parameters; only validated metric names and sort directions become SQL syntax. Short guides are included completely; larger material uses a small BM25-style lexical search with location-preserving chunks. The answer receives a `retrieval_complete` flag so partial retrieval cannot justify a claim about the whole document.

SQLite checkpoints record graph execution and state. Successfully published assistant messages also store their selected ad cohort: a failed synthesis may leave a partial checkpoint, but it must not change what “those five” refers to. A local graph lock serializes turns. Queries run in worker threads so the API event loop and upload poller remain responsive.

Uploads are written using UUID storage names and inserted as queued jobs. A transactional claim moves a job to processing. Extraction and indexing commit source chunks before the job becomes ready. On startup, processing jobs return to queued and unfinished traces are marked interrupted. Failures become visible job states. The pipeline accepts UTF-8 text and text-based PDFs up to 10 MB, 100 PDF pages and 2 million extracted characters. It rejects empty, unsupported, encrypted, textless and malformed inputs. It does not perform OCR.

OpenTelemetry SDK spans are mirrored to SQLite for inspection without another service. Every chat turn/upload is a root trace, every graph node/tool/model attempt is a child span, and every span records inputs, outputs/error and latency. Only LLM spans carry token usage and estimated model cost; deterministic processing records zero tokens/cost. Each physical retry has its own span. No LangSmith account is needed; LangSmith is an indirect LangGraph dependency and is not configured as the tracing backend.

## Verify

All local checks, including the production UI build:

```powershell
python scripts/start.py --check
```

Individual commands on Windows (use `.venv/bin/python` on macOS/Linux):

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m evals.run --output test-results/evaluation-demo.json
.\.venv\Scripts\python.exe scripts/check_provider.py
.\.venv\Scripts\python.exe -m evals.run --live --output test-results/evaluation-live.json
cd frontend
npm run build
npm test -- --run
```

The ten evaluation cases include expected rankings, guide rules, combined compliance, absent policy and a restart follow-up. Expected ranking fixtures are committed and independently recomputed from raw rows in Python, then compared with the SQL tool's results. Numeric table values, source IDs and trace presence are checked. Live results include actual answers and cost estimates; they are separate from offline results. Frontend component tests simulate uploads, polling, chat, sources, metrics, traces and errors with mocked API responses; they are distinct from browser end-to-end tests. See [evaluation design](evals/README.md) and [verification evidence](docs/VERIFICATION.md). CI runs the offline suite, component tests and UI build without API secrets.

## Main decisions and trade-offs

- **FastAPI + one origin:** a small API and a static production UI need no separate frontend service or CORS configuration.
- **SQLite:** durable data and checkpointing without infrastructure, appropriate for a single-user take-home. It is not a horizontally scalable queue/database strategy.
- **Structured Gemini planning:** routing supports mixed questions and follow-ups, while safe deterministic tools do calculations. Explicit scope safeguards prevent old cohorts leaking into standalone questions.
- **Local retrieval:** no embedding model, vector database or upload-model calls. Lexical search is cheap and inspectable, but weaker for semantic paraphrases and large corpora. Small guides get full coverage.
- **Evidence checks:** unknown citation IDs are rejected. Document answers without citations are rejected unless they explicitly abstain. Sources are escaped text in the UI. These checks do not prove every model interpretation is correct.
- **Durable poller:** restart recovery without Redis/Celery. Scaling to multiple app instances requires a shared queue, lease/heartbeat and database migration.
- **Scope discipline:** required features first. Video ingestion, streaming, MCP exposure, public hosting and authentication are omitted. Optional CI evaluations and conversation cost display are included.

## Costs

Upload extraction/chunking/retrieval runs locally with **zero LLM calls**, so estimated model cost per upload is **$0** (storage/CPU are excluded). A normal chat uses two successful LLM calls: planning and synthesis. A turn with 4,000 input tokens and 1,000 output/thinking tokens at the configured illustrative rates of **$0.25 / million input** and **$1.50 / million output** costs about **$0.0025**. Longer guides/history and retries increase usage. Trace estimates use provider-reported token counts, including thinking tokens where reported; they are not billing receipts. Free-tier billing may be zero. Update the two rates in `.env` for your actual model/tier. Check [Google's pricing](https://ai.google.dev/gemini-api/docs/pricing#gemini-3.1-flash-lite) before relying on estimates.

## Assumptions and limitations

- This is a localhost, single-user app. Conversation scoping prevents accidental retrieval across chats, but there is no authentication or tenant authorization. Do not expose it publicly without adding those controls. The API permits anyone with local access to list conversations and traces.
- Provider output can still misunderstand a rule or miss a relevant paragraph. A lack of matching excerpts is reported as limited evidence; nuanced compliance decisions need review. Deterministic demo comparisons use simple lexical checks.
- Model calls have bounded retries for temporary faults, and all failed attempts remain visible. If a provider fails before reporting usage, the true billed usage may be unknown; the estimate records only reported tokens.
- Upload jobs recover on restart, but there is no cancellation/retry button, deduplication or automatic data retention policy. A hard crash during initial file/job creation can leave an orphan file.
- PDFs must contain extractable text. There is no OCR, video, transcription or image analysis. CPU/memory limits for hostile PDFs should be enforced by a sandboxed worker in a public deployment.
- Filtered aggregate totals are intentionally rejected with guidance to request rankings; supported aggregate totals cover the entire seeded dataset.
- Health reports key presence/configuration, not key validity. Use the safe provider check or a live chat to test connectivity.
- Browser automation availability limited full UI interaction verification in this environment; see the verification record for observed coverage. Docker and hosted deployment were not verified.

## With another week

Add authentication and tenant-scoped authorization, Postgres plus a leased job queue, hybrid semantic retrieval with coverage-aware summaries, stronger citation/claim evaluation and adversarial tests, streaming/cancellation, OCR/video with timestamp citations, and a hosted deployment with persistent storage and managed tracing.

## Project map

```text
backend/             API, configuration, graph, storage, extraction and seed
frontend/            React/TypeScript app and production build configuration
samples/             Original sample guide, intentionally silent on discounts
tests/               Storage, API, graph and regression tests
evals/               Ten committed cases and runnable evaluation script
scripts/             One-command launcher, seed CLI and safe provider check
docs/                Initial plan/contracts, verification and submission checklist
requirements.lock    Exact tested backend versions
compose.yaml         Optional single-service container setup
```

The original [plan](docs/PLAN.md) and [interface contracts](docs/CONTRACTS.md) were prepared before the feature work. Read the [submission checklist](docs/SUBMISSION.md) for the recording and handoff steps.
