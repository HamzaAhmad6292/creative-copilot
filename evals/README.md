# Evaluation set

Run from the repository root:

```powershell
.\.venv\Scripts\python.exe -m evals.run
.\.venv\Scripts\python.exe -m evals.run --live --output test-results/evaluation-live.json
```

On macOS/Linux, use `.venv/bin/python` instead. The live run reads the server-side Gemini configuration and consumes provider quota. It never substitutes demo answers if Gemini fails.

The ten cases in `questions.json` contain committed expected ad IDs, the date range, source concepts, or an explicit abstention expectation. Each run creates an isolated database, seeds the real synthetic dataset, uploads `samples/brand-guide.txt`, and asks questions through the real LangGraph agent. The reference date is fixed to December 2, 2026, so last month means November 1 through November 30.

Numerical checks independently calculate ratios and rankings from raw SQLite rows using Python arithmetic, compare them with the committed fixture, then verify the returned ad order and numeric metrics. The follow-up case closes and reconstructs the agent before asking for the lowest cost per purchase within the prior CTR cohort. Document cases verify that citations resolve to ingested chunks, main rules are mentioned, missing discount policy is acknowledged, and the combined answer discusses each selected ad. The final case uses a separate conversation without documents.

The JSON report includes expected answers, actual prose and selected IDs, check results, trace IDs, latency and estimated cost. Demo reports clearly identify `provider: demo` and record zero model cost. A failed provider request records only its safe error class, avoiding accidental credential disclosure from SDK exceptions. The process exits nonzero if any case fails.

These deterministic assertions verify data correctness, source references and baseline behavior. They do not establish nuanced semantic quality or resistance to every prompt injection. Review live compliance answers and their traces before submission.
