"""Preview-specific behavior must not weaken local durability defaults."""
import json

from fastapi.testclient import TestClient

from backend.api import create_app
from backend.config import ROOT, Settings


def test_vercel_uses_temporary_storage_even_with_a_local_data_setting(tmp_path, monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("COPILOT_DATA_DIR", "./data")
    monkeypatch.setenv("COPILOT_PROVIDER", "demo")
    monkeypatch.setattr("backend.config.tempfile.gettempdir", lambda: str(tmp_path))
    settings = Settings.from_env()
    assert settings.ephemeral_preview
    assert settings.data_dir == tmp_path / "creative-copilot-preview"
    assert settings.max_upload_bytes == 3 * 1024 * 1024


def test_local_storage_stays_persistent_and_keeps_original_upload_limit(tmp_path, monkeypatch):
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.setenv("COPILOT_DATA_DIR", str(tmp_path))
    settings = Settings.from_env()
    assert not settings.ephemeral_preview
    assert settings.data_dir == tmp_path
    assert settings.max_upload_bytes == 10 * 1024 * 1024


def test_preview_upload_runs_in_response_lifecycle_without_continuous_poller(tmp_path):
    settings = Settings(data_dir=tmp_path, provider="demo", ephemeral_preview=True)
    with TestClient(create_app(settings, serve_frontend=False)) as client:
        health = client.get("/api/health").json()
        assert health["storage_mode"] == "ephemeral"
        assert client.get("/").status_code == 404  # Vite owns the public UI.
        cid = client.post("/api/conversations").json()["id"]
        response = client.post(f"/api/conversations/{cid}/uploads", files={"file": ("guide.txt", b"Use clear, honest language.", "text/plain")})
        assert response.status_code == 202
        upload = client.get(f"/api/uploads/{response.json()['id']}").json()
        assert upload["status"] == "ready"
        assert upload["chunks_count"] > 0
        # Trace evidence is saved before the request invocation completes.
        assert client.get(f"/api/conversations/{cid}/traces").json()


def test_preview_reports_its_actual_upload_limit(tmp_path):
    settings = Settings(data_dir=tmp_path, provider="demo", ephemeral_preview=True, max_upload_bytes=3 * 1024 * 1024)
    with TestClient(create_app(settings, serve_frontend=False)) as client:
        cid = client.post("/api/conversations").json()["id"]
        response = client.post(f"/api/conversations/{cid}/uploads", files={"file": ("large.txt", b"a" * (settings.max_upload_bytes + 1), "text/plain")})
        assert response.status_code == 413
        assert "3 MB" in response.json()["detail"]


def test_manifest_exposes_only_frontend_and_declares_runtime_binding():
    config = json.loads((ROOT / "vercel.json").read_text())
    assert set(config["services"]) == {"app", "frontend"}
    assert all(route["destination"]["service"] == "frontend" for route in config["rewrites"])
    assert config["rewrites"][0]["source"] == "/api/(.*)"
    assert config["rewrites"][0]["destination"]["path"] == "/api/proxy"
    assert config["services"]["frontend"]["bindings"] == [{"type": "service", "service": "app", "format": "url", "env": "APP_URL"}]
    assert "APP_URL" not in (ROOT / ".env.example").read_text()
    assert not {"framework", "functions", "installCommand", "buildCommand", "outputDirectory"} & config.keys()
