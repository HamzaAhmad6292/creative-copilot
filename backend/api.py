"""Single-origin API and durable ingestion worker lifecycle."""
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import logging

from fastapi import BackgroundTasks, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .agent import Copilot, ProviderError
from .config import ROOT, Settings
from .store import Store


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)


def create_app(settings: Settings | None = None, *, serve_frontend: bool = True):
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app):
        store = Store(settings.data_dir)
        agent = Copilot(settings, store)
        app.state.store, app.state.agent = store, agent
        stop = asyncio.Event()

        async def worker():
            while not stop.is_set():
                try:
                    processed = await asyncio.to_thread(store.process_next_upload)
                except Exception:
                    # Input failures are recorded on jobs; unexpected worker failures
                    # must not kill the poll loop or expose file/provider details.
                    logging.getLogger(__name__).error("Upload worker encountered an unexpected failure")
                    processed = False
                if not processed:
                    try:
                        await asyncio.wait_for(stop.wait(), timeout=0.25)
                    except TimeoutError:
                        pass

        # Serverless preview processing belongs to the request lifecycle. An
        # untracked perpetual task may be frozen as soon as an invocation ends.
        task = None if settings.ephemeral_preview else asyncio.create_task(worker())
        try:
            yield
        finally:
            stop.set()
            if task:
                await task
            await asyncio.to_thread(agent.close)

    app = FastAPI(title="Creative Copilot", version="1.0.0", lifespan=lifespan)

    def conversation_or_404(cid):
        conversation = app.state.store.get_conversation(cid)
        if not conversation:
            raise HTTPException(404, "Conversation not found")
        return conversation

    @app.get("/api/health")
    def health():
        return {"status": "ok", "provider": settings.provider,
                "model": settings.gemini_model if settings.provider == "gemini" else "deterministic demo",
                "configured": settings.provider == "demo" or bool(settings.gemini_api_key),
                "reference_date": settings.reference_date.isoformat(),
                "mode": "live" if settings.provider == "gemini" else "demo", "ads": app.state.store.ad_summary(),
                "storage_mode": "ephemeral" if settings.ephemeral_preview else "durable-local",
                "max_upload_bytes": settings.max_upload_bytes}

    @app.get("/api/conversations")
    def conversations():
        return app.state.store.list_conversations()

    @app.post("/api/conversations", status_code=201)
    def new_conversation():
        return app.state.store.create_conversation()

    @app.get("/api/conversations/{cid}/messages")
    def messages(cid: str):
        conversation_or_404(cid)
        return app.state.store.messages(cid)

    @app.post("/api/conversations/{cid}/chat")
    def chat(cid: str, request: ChatRequest):
        conversation_or_404(cid)
        message = request.message.strip()
        if not message:
            raise HTTPException(422, "Message cannot be blank")
        try:
            return app.state.agent.chat(cid, message)
        except ProviderError as exc:
            raise HTTPException(503, str(exc)) from None

    @app.get("/api/conversations/{cid}/uploads")
    def uploads(cid: str):
        conversation_or_404(cid)
        return app.state.store.list_uploads(cid)

    @app.post("/api/conversations/{cid}/uploads", status_code=202)
    async def upload(cid: str, background_tasks: BackgroundTasks, file: UploadFile = File(...)):
        conversation_or_404(cid)
        filename = file.filename or "upload"
        # Both POSIX and Windows paths are prohibited regardless of host OS.
        if "/" in filename or "\\" in filename or ":" in filename or len(filename) > 180:
            raise HTTPException(400, "Use a plain filename without directories (maximum 180 characters)")
        if Path(filename).suffix.lower() not in {".pdf", ".txt"}:
            raise HTTPException(415, "Only PDF (.pdf) and UTF-8 text (.txt) files are supported")
        try:
            content = await file.read(settings.max_upload_bytes + 1)
        finally:
            await file.close()
        if len(content) > settings.max_upload_bytes:
            raise HTTPException(413, f"File exceeds the {settings.max_upload_bytes / 1024 / 1024:g} MB upload limit")
        if not content:
            raise HTTPException(400, "File is empty")
        try:
            result = await asyncio.to_thread(app.state.store.create_upload, cid, filename, content)
            if settings.ephemeral_preview:
                background_tasks.add_task(app.state.store.process_next_upload)
            return result
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.get("/api/uploads/{uid}")
    def upload_status(uid: str):
        result = app.state.store.get_upload(uid)
        if not result:
            raise HTTPException(404, "Upload not found")
        return result

    @app.get("/api/conversations/{cid}/traces")
    def traces(cid: str):
        conversation_or_404(cid)
        return app.state.store.list_traces(cid)

    @app.get("/api/traces/{tid}")
    def trace(tid: str):
        result = app.state.store.get_trace(tid)
        if not result:
            raise HTTPException(404, "Trace not found")
        return result

    @app.get("/api/ads")
    def ads():
        return app.state.store.query_ads(limit=50)

    if not serve_frontend:
        return app

    frontend = ROOT / "frontend" / "dist"
    if (frontend / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=frontend / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    def index():
        if not (frontend / "index.html").is_file():
            raise HTTPException(503, "Frontend is not built. Run python scripts/start.py")
        return FileResponse(frontend / "index.html")

    return app
