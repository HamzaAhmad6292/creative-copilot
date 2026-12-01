"""Integration checks for the graph, independent of paid model availability."""

from datetime import date
from contextlib import closing
from types import SimpleNamespace
from dataclasses import replace
import json
import sqlite3

import pytest

from backend.agent import Answer, Copilot, Plan, ProviderError
from backend.config import Settings
from backend.store import Store


@pytest.fixture
def setup(tmp_path):
    settings = Settings(data_dir=tmp_path, provider="demo", reference_date=date(2026, 12, 2))
    store = Store(tmp_path)
    conversation = store.create_conversation()
    copilot = Copilot(settings, store)
    yield settings, store, conversation["id"], copilot
    copilot.close()


def raw_ranking(store, metric, limit=5, start=None, end=None, ad_ids=None, ascending=False):
    """Use raw rows and Python arithmetic, independent of the query tool's SQL."""
    with closing(sqlite3.connect(store.db_path)) as connection:
        connection.row_factory = sqlite3.Row
        ads = [dict(row) for row in connection.execute("SELECT * FROM ads")]
    if start:
        ads = [ad for ad in ads if start <= ad["launched_on"] < end]
    if ad_ids is not None:
        ads = [ad for ad in ads if ad["ad_id"] in ad_ids]

    def score(ad):
        numerator, denominator = {
            "roas": (ad["revenue"], ad["spend"]),
            "ctr": (ad["clicks"], ad["impressions"]),
            "cpp": (ad["spend"], ad["purchases"]),
        }.get(metric, (ad.get(metric), 1))
        return numerator / denominator if denominator else None

    ads = [ad for ad in ads if score(ad) is not None]
    return sorted(ads, key=lambda ad: (score(ad) if ascending else -score(ad), ad["ad_id"]))[:limit]


def test_previous_calendar_month_and_calculated_metrics(setup):
    _, store, conversation_id, copilot = setup
    result = copilot.chat(conversation_id, "Which five ads had the best ROAS last month?")
    expected = raw_ranking(store, "roas", start="2026-11-01", end="2026-12-01")
    assert [ad["ad_id"] for ad in result["ads"]] == [ad["ad_id"] for ad in expected]
    for ad in result["ads"]:
        assert ad["roas"] == pytest.approx(ad["revenue"] / ad["spend"])
        assert "2026-11-01" <= ad["launched_on"] < "2026-12-01"


def test_followup_uses_selected_ids_after_restart(setup):
    settings, store, conversation_id, copilot = setup
    selected = copilot.chat(conversation_id, "Which five ads have the highest CTR?")["ads"]
    selected_ids = [ad["ad_id"] for ad in selected]
    assert selected_ids == [ad["ad_id"] for ad in raw_ranking(store, "ctr")]
    copilot.close()
    reopened = Copilot(settings, Store(settings.data_dir))
    try:
        answer = reopened.chat(conversation_id, "Of those five, which had the lowest cost per purchase?")
        expected = raw_ranking(store, "cpp", limit=1, ad_ids=selected_ids, ascending=True)
        assert answer["ads"][0]["ad_id"] == expected[0]["ad_id"]
        assert all(ad["ad_id"] in selected_ids for ad in answer["ads"])
        assert len(store.messages(conversation_id)) == 4
    finally:
        reopened.close()


def test_brand_guide_citations_resolve_and_absence_is_explicit(setup):
    _, store, conversation_id, copilot = setup
    guide = b"Brand voice: use a conversational tone.\nNever promise guaranteed outcomes.\nAvoid superlatives such as best and perfect.\nUse a clear call to action.\n"
    upload = store.create_upload(conversation_id, "guide.txt", guide)
    assert store.process_next_upload()
    assert store.get_upload(upload["id"])["status"] == "ready"
    response = copilot.chat(conversation_id, "What are the main rules in the brand guide I uploaded?")
    assert response["citations"]
    source_ids = {chunk["id"] for chunk in store.all_chunks(conversation_id)}
    for citation in response["citations"]:
        assert citation["id"] in source_ids
        assert citation["filename"] == "guide.txt"
        assert citation["text"]
        assert citation["line_start"] >= 1
    absent = copilot.chat(conversation_id, "What does the brand guide say about discounts?")
    text = absent["message"]["content"].lower()
    assert any(phrase in text for phrase in ("does not", "doesn't", "no ", "nothing", "not find", "not mention", "isn't", "insufficient"))
    assert "discount" in text


def test_combined_answer_and_trace_hierarchy(setup):
    _, store, conversation_id, copilot = setup
    store.create_upload(conversation_id, "guide.txt", b"Brand rules: never promise guaranteed outcomes. Avoid best or perfect. Use a conversational tone and a clear call to action.")
    store.process_next_upload()
    result = copilot.chat(conversation_id, "Do the hooks of our five ads with the highest CTR follow the brand guide? Point to the rules they break.")
    assert len(result["ads"]) == 5
    assert result["citations"]
    trace = store.get_trace(result["trace_id"])
    assert trace["spans"]
    assert {"turn", "node", "tool", "llm"} <= {span["kind"] for span in trace["spans"]}
    span_ids = {span["id"] for span in trace["spans"]}
    for span in trace["spans"]:
        assert span["latency_ms"] >= 0
        assert span["input_tokens"] >= 0
        assert span["output_tokens"] >= 0
        assert span["cost_usd"] == 0
        assert not span.get("error")
        assert span["parent_id"] is None or span["parent_id"] in span_ids
    assert trace["input_tokens"] == 0  # Demo must not invent model token usage.
    assert trace["output_tokens"] == 0


def test_documents_from_other_conversation_are_not_retrieved(setup):
    _, store, conversation_id, copilot = setup
    other = store.create_conversation()["id"]
    store.create_upload(other, "private.txt", b"SECRET-CAMPAIGN-XYZ: our brand requires purple everywhere.")
    store.process_next_upload()
    result = copilot.chat(conversation_id, "What are the main rules in the brand guide I uploaded?")
    assert not result["citations"]
    assert "SECRET-CAMPAIGN-XYZ" not in result["message"]["content"]


def test_unknown_model_source_id_is_rejected_and_traced(setup, monkeypatch):
    _, store, conversation_id, copilot = setup
    store.create_upload(conversation_id, "guide.txt", b"Brand rule: use a conversational tone.")
    store.process_next_upload()
    monkeypatch.setattr(copilot, "_demo_answer", lambda state: Answer(answer="Invented policy [source:made-up]", source_ids=["made-up"]))
    with pytest.raises(ProviderError, match="invalid source"):
        copilot.chat(conversation_id, "What are the main rules in the brand guide I uploaded?")
    traces = store.list_traces(conversation_id)
    failed = [store.get_trace(trace["trace_id"]) for trace in traces]
    assert any(any(span.get("error") for span in trace["spans"]) for trace in failed)
    assert not store.messages(conversation_id)


def test_failed_turn_does_not_replace_last_answered_ad_selection(setup, monkeypatch):
    _, store, conversation_id, copilot = setup
    original = copilot.chat(conversation_id, "Which five ads have the highest CTR?")["ads"]
    original_ids = [ad["ad_id"] for ad in original]

    def failed_answer(state):
        raise ProviderError("Synthetic synthesis failure")

    with monkeypatch.context() as patch:
        patch.setattr(copilot, "_demo_answer", failed_answer)
        with pytest.raises(ProviderError, match="Synthetic synthesis failure"):
            copilot.chat(conversation_id, "Which five ads had the best ROAS last month?")
    result = copilot.chat(conversation_id, "Of those five, which had the lowest cost per purchase?")
    expected = raw_ranking(store, "cpp", limit=1, ad_ids=original_ids, ascending=True)
    assert result["ads"][0]["ad_id"] == expected[0]["ad_id"]
    assert len(store.messages(conversation_id)) == 4


@pytest.mark.parametrize("question", [
    "What does the brand guide say about discounts and tone?",
    "What does the brand guide say about discounts?",
])
def test_large_document_absence_is_limited_to_retrieval(setup, question):
    _, store, conversation_id, copilot = setup
    content = "\n".join(f"Brand guide section {index}: keep a conversational tone and friendly voice." for index in range(600))
    store.create_upload(conversation_id, "large-guide.txt", content.encode())
    store.process_next_upload()
    assert len(store.all_chunks(conversation_id, limit=100)) > 20
    result = copilot.chat(conversation_id, question)
    text = result["message"]["content"].lower()
    assert "retrieved" in text or "search" in text
    assert "no uploaded evidence is available" not in text


@pytest.mark.parametrize("metric,question", [
    ("spend", "Which three ads had the highest spend?"),
    ("revenue", "Which three ads had the highest revenue?"),
    ("purchases", "Which three ads had the most purchases?"),
])
def test_additional_metrics_are_calculated_not_estimated(setup, metric, question):
    _, store, conversation_id, copilot = setup
    result = copilot.chat(conversation_id, question)
    expected = raw_ranking(store, metric, limit=3)
    assert [ad["ad_id"] for ad in result["ads"]] == [ad["ad_id"] for ad in expected]


def test_fresh_question_cannot_inherit_previous_cohort_from_model(setup, monkeypatch):
    _, store, conversation_id, copilot = setup
    copilot.chat(conversation_id, "Which five ads have the highest CTR?")
    original_planner = copilot._demo_plan
    fresh_question = "Which three ads had the highest spend?"

    def stale_plan(question):
        if question == fresh_question:
            return Plan(ads="rank", metric="spend", limit=3, previous_selection=True)
        return original_planner(question)

    monkeypatch.setattr(copilot, "_demo_plan", stale_plan)
    result = copilot.chat(conversation_id, fresh_question)
    expected = raw_ranking(store, "spend", limit=3)
    assert [ad["ad_id"] for ad in result["ads"]] == [ad["ad_id"] for ad in expected]


@pytest.mark.parametrize("failures_before_success", [1, 3])
def test_provider_retry_attempts_have_individual_safe_trace_spans(setup, monkeypatch, failures_before_success):
    settings, store, conversation_id, _ = setup
    live_settings = replace(settings, provider="gemini", gemini_api_key="")
    copilot = Copilot(live_settings, store)
    calls = []
    waits = []
    raw_secret_marker = "synthetic-secret-in-provider-request-url"

    class Unavailable(Exception):
        code = 503

    def generate_content(**kwargs):
        calls.append(kwargs)
        if len(calls) <= failures_before_success:
            raise Unavailable(f"https://provider.invalid/request?key={raw_secret_marker}")
        schema = kwargs["config"].response_schema
        value = Plan(ads="rank", metric="ctr", limit=5) if schema is Plan else Answer(answer="The database-calculated results are shown in the table.")
        return SimpleNamespace(text=value.model_dump_json(), usage_metadata=SimpleNamespace(prompt_token_count=10, candidates_token_count=5, thoughts_token_count=2))

    copilot.client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content), close=lambda: None)
    monkeypatch.setattr("backend.agent.time.sleep", lambda seconds: waits.append(seconds))
    try:
        if failures_before_success == 3:
            with pytest.raises(ProviderError, match="temporarily unavailable"):
                copilot.chat(conversation_id, "Which five ads have the highest CTR?")
            assert len(calls) == 3
            assert waits == [0.5, 1.0]
            assert not store.messages(conversation_id)
            trace_id = store.list_traces(conversation_id)[0]["trace_id"]
        else:
            result = copilot.chat(conversation_id, "Which five ads have the highest CTR?")
            assert len(calls) == 3  # Failed plan, successful plan, successful answer.
            assert waits == [0.5]
            assert len(result["ads"]) == 5
            trace_id = result["trace_id"]
        trace = store.get_trace(trace_id)
        model_spans = [span for span in trace["spans"] if span["kind"] == "llm"]
        assert len(model_spans) == len(calls)
        failed = [span for span in model_spans if span.get("error")]
        assert len(failed) == failures_before_success
        assert all(span["input_tokens"] == 0 and span["output_tokens"] == 0 for span in failed)
        assert raw_secret_marker not in json.dumps(trace)
        successful = 0 if failures_before_success == 3 else 2
        assert trace["input_tokens"] == 10 * successful
        assert trace["output_tokens"] == 7 * successful
        expected_cost = successful * (10 * settings.input_cost_per_million + 7 * settings.output_cost_per_million) / 1_000_000
        assert trace["cost_usd"] == pytest.approx(expected_cost)
    finally:
        copilot.close()
