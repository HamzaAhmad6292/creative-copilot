from io import BytesIO
from pathlib import Path

import pytest
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject

from backend.seed import generate_ads
from backend.store import Store


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path)


def text_pdf(text="Never promise guaranteed results."):
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 12 Tf 40 720 Td ({text}) Tj ET".encode())
    page[NameObject("/Contents")] = writer._add_object(stream)
    result = BytesIO()
    writer.write(result)
    return result.getvalue()


def test_reproducible_seed_and_idempotent_startup(store):
    assert len(generate_ads()) == 48
    assert generate_ads() == generate_ads()
    assert Store(store.data_dir).ad_summary()["count"] == 48
    ads = generate_ads()
    assert {row["launched_on"][5:7] for row in ads} == {"10", "11", "12"}
    assert all(row["duration_s"] is None for row in ads if row["format"] == "image")


def test_calculated_ranking_and_calendar_boundaries(store):
    raw = [row for row in generate_ads() if "2026-11-01" <= row["launched_on"] < "2026-12-01"]
    expected = sorted(raw, key=lambda row: (-row["revenue"] / row["spend"], row["ad_id"]))[:5]
    actual = store.query_ads(start="2026-11-01", end="2026-12-01")
    assert [row["ad_id"] for row in actual] == [row["ad_id"] for row in expected]
    for row in actual:
        assert row["roas"] == row["revenue"] / row["spend"]
        assert row["ctr"] == row["clicks"] / row["impressions"]
        assert row["cpp"] == row["spend"] / row["purchases"]
    summary = store.ad_summary()
    assert summary["roas"] == sum(row["revenue"] for row in generate_ads()) / sum(row["spend"] for row in generate_ads())


def test_selection_followup_and_filters(store):
    top = store.query_ads(metric="ctr")
    ids = [row["ad_id"] for row in top]
    lowest = store.query_ads(metric="cpp", ad_ids=ids, ascending=True, limit=1)
    assert lowest[0]["ad_id"] == min(top, key=lambda row: row["cpp"])["ad_id"]
    assert store.query_ads(ad_ids=[]) == []
    assert all(row["format"] == "image" for row in store.query_ads(format="image", limit=100))
    assert store.query_ads(campaign="' OR 1=1--") == []


def test_null_denominators_do_not_become_infinity_or_rank(store):
    with store.connection() as db:
        db.execute("UPDATE ads SET spend=0,purchases=0,impressions=0 WHERE ad_id='AD-0001'")
    for metric in ("roas", "ctr", "cpp"):
        assert "AD-0001" not in [row["ad_id"] for row in store.query_ads(metric=metric, limit=100)]
    row = store.query_ads(metric="revenue", ad_ids=["AD-0001"])[0]
    assert row["roas"] is None and row["ctr"] is None and row["cpp"] is None


@pytest.mark.parametrize("kwargs", [
    {"metric": "spend; DROP TABLE ads"}, {"limit": 0}, {"limit": 1001},
    {"start": "yesterday"}, {"start": "2026-12-01", "end": "2026-11-01"},
    {"format": "html"},
])
def test_rejects_invalid_ad_queries(store, kwargs):
    with pytest.raises(ValueError):
        store.query_ads(**kwargs)


def test_conversation_messages_survive_new_store(store):
    conversation = store.create_conversation()
    store.add_message(conversation["id"], "user", "Which ads won?")
    message = store.add_message(conversation["id"], "assistant", "Here they are", ads=[{"ad_id": "AD-0001"}], trace_id="trace")
    restarted = Store(store.data_dir)
    assert restarted.get_conversation(conversation["id"])["title"] == "Which ads won?"
    assert restarted.messages(conversation["id"])[1] == message
    assert restarted.messages("unknown") == []


def test_text_ingestion_sources_and_conversation_isolation(store):
    first, second = store.create_conversation(), store.create_conversation()
    upload = store.create_upload(first["id"], "brand.txt", b"Brand guide\nNever guarantee results.\nUse one clear CTA.\n")
    assert upload["status"] == "queued"
    assert store.search_chunks(first["id"], "guarantee") == []
    assert store.process_next_upload() is True
    assert store.process_next_upload() is False
    assert store.get_upload(upload["id"])["status"] == "ready"
    chunk = store.search_chunks(first["id"], "guarantee")[0]
    assert chunk["filename"] == "brand.txt"
    assert chunk["page"] is None and chunk["line_start"] == 1 and chunk["line_end"] == 3
    assert "lines 1-3" in chunk["label"]
    assert store.search_chunks(first["id"], "discount") == []
    assert store.all_chunks(second["id"]) == []
    traces = store.list_traces(first["id"])
    trace = store.get_trace(traces[0]["trace_id"])
    assert {span["kind"] for span in trace["spans"]} == {"upload", "node", "tool"}
    assert all(span["status"] == "completed" for span in trace["spans"])


def test_pdf_ingestion_cites_page(store):
    conv = store.create_conversation()
    upload = store.create_upload(conv["id"], "guide.pdf", text_pdf())
    store.process_next_upload()
    assert store.get_upload(upload["id"])["status"] == "ready"
    citation = store.search_chunks(conv["id"], "guaranteed")[0]
    assert citation["page"] == 1 and "page 1" in citation["label"]
    assert "Never promise" in citation["text"]


def test_ingestion_restart_requeues_unfinished_job(store):
    conv = store.create_conversation()
    upload = store.create_upload(conv["id"], "guide.txt", b"Use a conversational tone.")
    with store.connection() as db:
        db.execute("UPDATE uploads SET status='processing' WHERE id=?", (upload["id"],))
    restarted = Store(store.data_dir)
    assert restarted.get_upload(upload["id"])["status"] == "queued"
    restarted.process_next_upload()
    assert restarted.get_upload(upload["id"])["status"] == "ready"
    assert len(restarted.all_chunks(conv["id"])) == 1


@pytest.mark.parametrize("filename,content,error", [
    ("broken.pdf", b"not a pdf", "PDF header"),
    ("invalid.txt", b"\xff\xfe", "UTF-8"),
    ("binary.txt", b"hello\x00binary", "plain UTF-8"),
    ("empty-text.txt", b"   \n\t", "No readable text"),
])
def test_ingestion_errors_are_durable_and_traced(store, filename, content, error):
    conv = store.create_conversation()
    upload = store.create_upload(conv["id"], filename, content)
    assert store.process_next_upload() is True
    result = store.get_upload(upload["id"])
    assert result["status"] == "failed" and error in result["error"]
    trace = store.get_trace(store.list_traces(conv["id"])[0]["trace_id"])
    assert trace["spans"][0]["error"]
    assert store.all_chunks(conv["id"]) == []


def test_encrypted_and_textless_pdf_fail_cleanly(store):
    conv = store.create_conversation()
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    output = BytesIO()
    writer.write(output)
    blank = store.create_upload(conv["id"], "blank.pdf", output.getvalue())
    writer.encrypt("secret")
    encrypted = BytesIO()
    writer.write(encrypted)
    locked = store.create_upload(conv["id"], "locked.pdf", encrypted.getvalue())
    store.process_next_upload()
    store.process_next_upload()
    assert "No readable text" in store.get_upload(blank["id"])["error"]
    assert "Encrypted" in store.get_upload(locked["id"])["error"]


def test_upload_validation_and_safe_storage_names(store):
    conv = store.create_conversation()
    for filename, content in [("guide.exe", b"data"), ("guide.txt", b""), ("guide.txt", b"x" * (10 * 1024 * 1024 + 1))]:
        with pytest.raises(ValueError):
            store.create_upload(conv["id"], filename, content)
    with pytest.raises(ValueError):
        store.create_upload("missing-conversation", "guide.txt", b"data")
    upload = store.create_upload(conv["id"], "../../outside.txt", b"Text")
    assert upload["filename"] == "outside.txt"
    assert "storage_name" not in upload
    files = list(store.upload_dir.iterdir())
    assert len(files) == 1 and files[0].parent == store.upload_dir
    assert files[0].name == upload["id"] + ".txt"


def test_trace_hierarchy_usage_and_error_outputs(store):
    conv = store.create_conversation()
    with pytest.raises(RuntimeError):
        with store.trace_span(conv["id"], "test-trace", "Chat", "turn", {"message": "hello"}) as root:
            with store.trace_span(conv["id"], "test-trace", "Model", "llm", {"prompt": "hello"}, parent_id=root.id) as child:
                child.output({"text": "response"})
                child.usage(100, 20, 0.004)
            raise RuntimeError("Controlled failure")
    trace = store.get_trace("test-trace")
    assert trace["input_tokens"] == 100 and trace["output_tokens"] == 20
    assert trace["cost_usd"] == pytest.approx(0.004)
    assert trace["spans"][1]["parent_id"] == trace["spans"][0]["id"]
    assert trace["spans"][1]["outputs"] == {"text": "response"}
    assert trace["spans"][0]["error"] == "Controlled failure"
    assert trace["latency_ms"] > 0
    assert store.list_traces(conv["id"])[0]["cost_usd"] == pytest.approx(0.004)
    assert store.get_trace("missing") is None


def test_long_lines_keep_source_locations_without_huge_chunks(store):
    conv = store.create_conversation()
    upload = store.create_upload(conv["id"], "long.txt", ("x" * 5000 + "\nSpecific brand rule").encode())
    store.process_next_upload()
    chunks = store.all_chunks(conv["id"])
    assert store.get_upload(upload["id"])["status"] == "ready"
    assert all(len(chunk["text"]) <= 1600 for chunk in chunks)
    assert chunks[0]["line_start"] == chunks[0]["line_end"] == 1
    assert store.search_chunks(conv["id"], "specific")[0]["line_end"] == 2
