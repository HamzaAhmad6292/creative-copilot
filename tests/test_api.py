"""HTTP contract checks using a real worker and isolated persistent databases."""

from datetime import date
from dataclasses import replace
import io
import time

from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
import pytest

from backend.api import create_app
from backend.config import Settings


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path, provider="demo", reference_date=date(2026, 12, 2))


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as active:
        yield active


def conversation(client):
    response = client.post("/api/conversations")
    assert response.status_code in (200, 201)
    return response.json()["id"]


def wait_upload(client, upload_id):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        response = client.get(f"/api/uploads/{upload_id}")
        assert response.status_code == 200
        upload = response.json()
        if upload["status"] in ("ready", "failed"):
            return upload
        time.sleep(0.05)
    pytest.fail("Background ingestion did not finish within eight seconds")


def text_pdf():
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 12 Tf 50 700 Td (Our brand voice is conversational. Never promise guaranteed outcomes.) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(content)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def test_health_and_seed_data_contract(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    health = response.json()
    assert health["status"] == "ok"
    assert health["provider"] == "demo"
    assert health["mode"] == "demo"
    assert health["reference_date"] == "2026-12-02"
    ads = client.get("/api/ads").json()
    assert len(ads) >= 30
    assert health["ads"]["count"] == len(ads)


@pytest.mark.parametrize("filename,content,is_pdf", [("guide.txt", b"Brand rule: conversational voice. Never promise guaranteed outcomes.", False), ("guide.pdf", None, True)])
def test_upload_process_chat_and_inspect_trace(client, filename, content, is_pdf):
    conversation_id = conversation(client)
    response = client.post(f"/api/conversations/{conversation_id}/uploads", files={"file": (filename, text_pdf() if is_pdf else content, "application/pdf" if is_pdf else "text/plain")})
    assert response.status_code == 202
    upload = wait_upload(client, response.json()["id"])
    assert upload["status"] == "ready", upload.get("error")
    assert upload["chunks_count"] >= 1
    result = client.post(f"/api/conversations/{conversation_id}/chat", json={"message": "What are the main rules in the brand guide I uploaded?"})
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["citations"]
    if is_pdf:
        assert body["citations"][0]["page"] == 1
    history = client.get(f"/api/conversations/{conversation_id}/messages").json()
    assert [entry["role"] for entry in history] == ["user", "assistant"]
    traces = client.get(f"/api/conversations/{conversation_id}/traces").json()
    assert len(traces) >= 2  # Both background ingestion and chat are traceable.
    detail = client.get(f"/api/traces/{body['trace_id']}")
    assert detail.status_code == 200
    assert detail.json()["spans"]


def test_http_conversation_survives_app_restart(settings):
    with TestClient(create_app(settings)) as client:
        conversation_id = conversation(client)
        selected = client.post(f"/api/conversations/{conversation_id}/chat", json={"message": "Which five ads have the highest CTR?"}).json()["ads"]
    with TestClient(create_app(settings)) as client:
        assert client.get(f"/api/conversations/{conversation_id}/messages").status_code == 200
        response = client.post(f"/api/conversations/{conversation_id}/chat", json={"message": "Of those five, which had the lowest cost per purchase?"})
        assert response.status_code == 200, response.text
        eligible = [ad for ad in selected if ad["purchases"]]
        expected = min(eligible, key=lambda ad: (ad["spend"] / ad["purchases"], ad["ad_id"]))
        assert response.json()["ads"][0]["ad_id"] == expected["ad_id"]


def test_invalid_uploads_and_blank_chat_are_rejected(client):
    conversation_id = conversation(client)
    endpoint = f"/api/conversations/{conversation_id}/uploads"
    assert client.post(endpoint, files={"file": ("program.exe", b"MZfake", "application/octet-stream")}).status_code in (400, 415, 422)
    assert client.post(endpoint, files={"file": ("empty.txt", b"", "text/plain")}).status_code in (400, 422)
    assert client.post(f"/api/conversations/{conversation_id}/chat", json={"message": "   "}).status_code in (400, 422)
    malformed = client.post(endpoint, files={"file": ("broken.pdf", b"%PDF broken", "application/pdf")})
    if malformed.status_code == 202:
        failed = wait_upload(client, malformed.json()["id"])
        assert failed["status"] == "failed"
        assert failed["error"]
    else:
        assert malformed.status_code in (400, 422)


def test_size_limit_is_enforced(settings):
    settings = replace(settings, max_upload_bytes=64)
    with TestClient(create_app(settings)) as client:
        conversation_id = conversation(client)
        response = client.post(f"/api/conversations/{conversation_id}/uploads", files={"file": ("large.txt", b"a" * 65, "text/plain")})
        assert response.status_code == 413


def test_missing_resources_are_404(client):
    assert client.get("/api/conversations/missing/messages").status_code == 404
    assert client.get("/api/uploads/missing").status_code == 404
    assert client.get("/api/traces/missing").status_code == 404
    assert client.post("/api/conversations/missing/chat", json={"message": "Hello"}).status_code == 404


def test_unconfigured_live_provider_fails_visibly_without_demo_fallback(settings):
    live_settings = replace(settings, provider="gemini", gemini_api_key="")
    with TestClient(create_app(live_settings)) as client:
        assert client.get("/api/health").json()["configured"] is False
        conversation_id = conversation(client)
        response = client.post(f"/api/conversations/{conversation_id}/chat", json={"message": "Which five ads have the highest CTR?"})
        assert response.status_code == 503
        assert "Gemini" in response.json()["detail"]
        assert client.get(f"/api/conversations/{conversation_id}/messages").json() == []
        traces = client.get(f"/api/conversations/{conversation_id}/traces").json()
        assert traces
        trace = client.get(f"/api/traces/{traces[0]['trace_id']}").json()
        assert any(span.get("error") for span in trace["spans"])
