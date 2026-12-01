# Verification record

Date: December 2, 2026 (Asia/Karachi). Host: Windows, Python 3.14.4, Node 24.15.0, npm 12.0.2. API key is stored only in ignored `.env`; it is not included in this record or source archive.

## Results

| Check | Observed result |
| --- | --- |
| Backend prerequisite imports | FastAPI, LangGraph, SQLite checkpointer, Google GenAI, pypdf and OpenTelemetry imported successfully |
| Dependency consistency | `pip check`: no broken requirements |
| Python tests | 45 passed, including 22 storage and 23 agent/API cases |
| Offline evaluation | 10/10 passed; zero model tokens/cost; [report](evaluation-demo.json) |
| Live Gemini evaluation | 10/10 passed using gemini-3.1-flash-lite; [report](evaluation-live.json) |
| Live estimated model cost | $0.008585 across ten successful evaluation turns (not a billing receipt) |
| TypeScript and production UI | `npm run build` passed; strict TypeScript compilation and Vite production assets generated |
| Frontend component interactions | 10/10 passed with Vitest/jsdom and mocked HTTP responses; boot/history, upload polling/errors, chat, exact metric rendering, sources, trace inspection, provider errors, ad search and narrow-screen context access |
| Frontend dependency audit | Zero reported vulnerabilities after updating test tooling; npm lock and supported Node engine range synchronized |
| One-command check | `.venv/Scripts/python.exe scripts/start.py --check` completed the install/build/Python tests/offline evaluations successfully |
| HTTP serving | Local root, health and ad-list endpoints returned 200; 48 seeded rows returned |
| Live HTTP workflow | Actual upload endpoint reached Ready, then three Gemini chat requests returned grounded answers and inspectable traces; [report](http-smoke.json) |
| Browser observation | Application opened in Chrome; desktop layout and initial accessible controls inspected |
| Docker / deployment | Not executed; Docker unavailable; no hosted backend provisioned |

## What was exercised

- Exact SQL ROAS/CTR/CPP ratios, calendar-month boundaries, independent raw-data expected rankings, metric allowlists and bound query values.
- Persistent histories and selected cohorts after reconstructing the graph and after restarting the API lifecycle.
- Failed-turn cohort isolation: a failed synthesis does not change what the next follow-up refers to.
- Fresh standalone question scope: a model cannot reuse an old cohort without an explicit current-question reference.
- Background TXT/PDF ingestion and polling, ready/failed states, page/line source locations, restart recovery and conversation-scoped retrieval.
- Unsupported, oversized, empty, malformed, encrypted, binary and textless files; safe filenames and zero-denominator metrics.
- Unknown model source IDs rejected; no-document and absent-discount abstention; partial retrieval distinguished from whole-document coverage.
- Trace hierarchy, inputs/outputs, timing, token/cost calculations, model failures, bounded retries, separate attempt spans and sanitized errors.
- Component interactions use mocked API responses and do not claim a real browser layout/interaction pass. The empty welcome no longer scrolls to the bottom; trace spans expose accessible labels and expanded state.
- Live source answers and combined compliance manually read from the evaluation report. The compliance answer identified guaranteed-results and unsupported-superlative hooks against the actual sample rules, and the discounts answer explicitly abstained.

## Failures found and corrected

The first live run passed 7/10. Two calls timed out, and one fresh spend-ranking question inherited the previous CTR cohort. The planner instruction and explicit-reference guard were corrected, with a regression test. Bounded explicit retries replaced opaque SDK retries, with separate trace spans and token/cost assertions. The next full live run passed all ten cases.

An independent review also identified selection state leaking from an unfinished checkpoint and overbroad absence wording after partial retrieval. Both were fixed and covered by regressions. The initial empty chat scrolled the welcome content down; this was found during desktop inspection and corrected.

## Verification limits

- Playwright MCP could not connect because its Chrome extension was absent. The browser access host was unavailable. Native Computer Use opened and inspected the app, then stopped before the upload interaction because it could not verify the current URL sufficiently to enforce policy. No further UI automation was attempted. Full interactive desktop/mobile browser acceptance is therefore unverified; API and simulated component coverage must not be described as equivalent.
- Provider latency varied. In the successful live suite, some turns completed in 2-8 seconds, while transient retries took roughly 33-92 seconds. The app reports errors after bounded attempts and never silently switches providers.
- Python 3.14 emits deprecation warnings from indirect LangSmith/Google SDK internals. They did not cause test failures.
- Docker recipe, Linux CI execution, public hosting, real multi-user authorization and optional video features were not verified or represented as delivered.
- Automated evaluation checks baseline expected outcomes; it does not prove nuanced compliance judgments, arbitrary numerical prose, all prompt-injection resistance or unlimited document coverage.

Reports are reproducible using the commands in the README. The evaluation databases are temporary: trace IDs inside saved evaluation reports identify those runs but are not expected to exist in the running app database. The HTTP smoke report identifies a conversation and traces retained in the local app database; choose the conversation beginning “What are the main rules…” to inspect it. The app's own chat/upload traces remain persistent and inspectable in its UI.
