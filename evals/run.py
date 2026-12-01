"""Run deterministic end-to-end graph evaluations, or the same set against Gemini.

Usage: python -m evals.run [--live] [--output test-results/evaluation.json]
"""

import argparse
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import time

from backend.agent import Copilot
from backend.config import Settings
from backend.store import Store

ROOT = Path(__file__).resolve().parents[1]


def rank_raw(rows, spec, previous):
    selected = rows
    if spec.get("start"):
        selected = [row for row in selected if spec["start"] <= row["launched_on"] < spec["end"]]
    if spec.get("scope"):
        scope = previous[spec["scope"]]
        selected = [row for row in selected if row["ad_id"] in scope]
    metric = spec["metric"]

    def score(row):
        if metric == "roas":
            return row["revenue"] / row["spend"] if row["spend"] else None
        if metric == "ctr":
            return row["clicks"] / row["impressions"] if row["impressions"] else None
        if metric == "cpp":
            return row["spend"] / row["purchases"] if row["purchases"] else None
        return row[metric]

    selected = [row for row in selected if score(row) is not None]
    selected = sorted(selected, key=lambda row: (score(row) if spec.get("ascending") else -score(row), row["ad_id"]))
    return [row["ad_id"] for row in selected[:spec["limit"]]]


def evaluate(result, case, rows, previous, source_ids):
    spec = case["expected"]
    text = result["message"]["content"].lower()
    actual_ids = [row["ad_id"] for row in result.get("ads", [])]
    checks = {}
    expected = dict(spec)
    if spec["type"] in ("ranking", "combined"):
        independently_calculated = rank_raw(rows, spec, previous)
        expected_ids = spec.get("ad_ids", independently_calculated)
        expected["ad_ids"] = expected_ids
        checks["seed_matches_expected_fixture"] = independently_calculated == expected_ids
        checks["exact_ad_ranking"] = actual_ids == expected_ids
        for row in result.get("ads", []):
            for metric, numerator, denominator in (("roas", "revenue", "spend"), ("ctr", "clicks", "impressions"), ("cpp", "spend", "purchases")):
                wanted = row[numerator] / row[denominator] if row[denominator] else None
                got = row.get(metric)
                checks[f"{row['ad_id']}_{metric}"] = (got is None if wanted is None else got is not None and abs(got - wanted) < 1e-6)
    if spec["type"] in ("sources", "combined"):
        citations = result.get("citations", [])
        checks["has_citations"] = bool(citations)
        checks["citations_resolve"] = all(citation["id"] in source_ids and bool(citation.get("text")) for citation in citations)
    if spec["type"] == "combined":
        checks["every_ad_discussed"] = all(ad_id.lower() in text for ad_id in expected["ad_ids"])
        checks["specific_rule_discussed"] = any(word in text for word in ("guarantee", "superlative", "claim"))
    if spec["type"] == "sources":
        alternatives = {
            "conversational": ("conversational", "friendly", "human"),
            "guarantee": ("guarantee", "promise", "outcome"),
            "superlative": ("superlative", "best", "perfect"),
            "call to action": ("call to action", "cta"),
        }
        for concept in spec["concepts"]:
            checks[f"mentions_{concept}"] = any(word in text for word in alternatives[concept])
    if spec["type"] == "abstention":
        checks["names_missing_topic"] = spec["topic"] in text
        checks["abstains"] = any(word in text for word in ("does not", "doesn't", "nothing", "no ", "not mention", "not find", "isn't", "insufficient"))
    if spec["type"] == "no_document":
        checks["no_invented_citations"] = not result.get("citations")
        checks["requests_source_or_abstains"] = any(word in text for word in ("upload", "no document", "no material", "no guide", "not have", "haven't", "insufficient"))
    previous[case["id"]] = actual_ids
    return checks, expected


def run(live=False):
    cases = json.loads((ROOT / "evals/questions.json").read_text(encoding="utf-8"))
    results = []
    with tempfile.TemporaryDirectory(prefix="creative-copilot-eval-") as directory:
        settings = replace(Settings.from_env(), data_dir=Path(directory), provider="gemini" if live else "demo", reference_date=date(2026, 12, 2))
        if live and not settings.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY must be configured to run --live")
        store = Store(settings.data_dir)
        with closing(sqlite3.connect(store.db_path)) as connection:
            connection.row_factory = sqlite3.Row
            raw_rows = [dict(row) for row in connection.execute("SELECT * FROM ads")]
        conversation_id = store.create_conversation()["id"]
        upload = store.create_upload(conversation_id, "brand-guide.txt", (ROOT / "samples/brand-guide.txt").read_bytes())
        store.process_next_upload()
        if store.get_upload(upload["id"])["status"] != "ready":
            raise RuntimeError("Evaluation guide ingestion failed")
        source_ids = {chunk["id"] for chunk in store.all_chunks(conversation_id)}
        previous = {}
        copilot = Copilot(settings, store)
        try:
            for case in cases:
                if case["expected"].get("restart_before"):
                    copilot.close()
                    store = Store(settings.data_dir)
                    copilot = Copilot(settings, store)
                target = store.create_conversation()["id"] if case["expected"].get("new_conversation") else conversation_id
                started = time.perf_counter()
                try:
                    result = copilot.chat(target, case["question"])
                    checks, expected = evaluate(result, case, raw_rows, previous, source_ids)
                    trace = store.get_trace(result["trace_id"])
                    checks["trace_recorded"] = bool(trace and trace["spans"])
                    results.append({"id": case["id"], "question": case["question"], "passed": all(checks.values()), "checks": checks, "expected": expected, "answer": result["message"]["content"], "ad_ids": [row["ad_id"] for row in result.get("ads", [])], "trace_id": result["trace_id"], "latency_ms": round((time.perf_counter() - started) * 1000, 2), "cost_usd": result.get("cost_usd", 0)})
                except Exception as exc:
                    # Never serialize arbitrary provider errors: some SDKs include URLs/credentials.
                    results.append({"id": case["id"], "question": case["question"], "passed": False, "error_type": type(exc).__name__, "latency_ms": round((time.perf_counter() - started) * 1000, 2)})
        finally:
            copilot.close()
    return {"provider": "gemini" if live else "demo", "reference_date": "2026-12-02", "timestamp": datetime.now(timezone.utc).isoformat(), "passed": sum(result["passed"] for result in results), "total": len(results), "cost_usd": sum(result.get("cost_usd", 0) for result in results), "results": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Use the configured Gemini API; consumes quota")
    parser.add_argument("--output", type=Path, default=ROOT / "test-results/evaluation.json")
    args = parser.parse_args()
    try:
        report = run(live=args.live)
    except Exception as exc:
        print(f"Evaluation setup failed ({type(exc).__name__}). Check provider configuration and dependencies.", file=sys.stderr)
        return 2
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    for result in report["results"]:
        failed = [name for name, passed in result.get("checks", {}).items() if not passed]
        detail = f" ({', '.join(failed)})" if failed else (f" ({result['error_type']})" if result.get("error_type") else "")
        print(f"{'PASS' if result['passed'] else 'FAIL'} {result['id']}{detail}")
    print(f"{report['passed']}/{report['total']} passed; provider={report['provider']}; estimated cost=${report['cost_usd']:.6f}")
    print(f"Report: {args.output}")
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
