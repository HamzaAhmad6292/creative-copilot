"""SQLite storage, durable ingestion, exact metrics, and local trace inspection.

This is deliberately a single-process deployment. All connections are short-lived;
upload claiming is transactional, and a restart retries unfinished ingestion.
"""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from datetime import date, datetime, timezone
from io import BytesIO
import json
import math
from pathlib import Path
import re
import sqlite3
import time
from uuid import uuid4

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.trace import Status, StatusCode
from pypdf import PdfReader

from .seed import generate_ads

_TRACER = TracerProvider().get_tracer("creative-copilot.storage")
_MAX_UPLOAD_BYTES = 10 * 1024 * 1024
_MAX_TEXT_CHARS = 2_000_000
_MAX_PAGES = 100
_MAX_CHUNKS = 2500
_METRICS = {"roas", "ctr", "cpp", "spend", "revenue", "purchases"}
_ADS_SELECT = """SELECT *,
    1.0*revenue/NULLIF(spend,0) AS roas,
    1.0*clicks/NULLIF(impressions,0) AS ctr,
    1.0*spend/NULLIF(purchases,0) AS cpp FROM ads"""
_STOP_WORDS = set("a an and are as at be by do does for from guide had have how i in is it main material me my of on or our rules say should that the their these they this to uploaded us was we what which with you your brand please about document documents summarize summarise".split())


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str, allow_nan=False)


def _tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [word[:-1] if len(word) > 4 and word.endswith("s") else word
            for word in words if word not in _STOP_WORDS]


class TraceSpan:
    def __init__(self, store, conversation_id, trace_id, name, kind, inputs, parent_id):
        self.store = store
        self.id = uuid4().hex
        self.trace_id = trace_id
        self.conversation_id = conversation_id
        self.name = name
        self.kind = kind
        self.inputs = inputs
        self.parent_id = parent_id
        self.outputs = None
        self.input_tokens = 0
        self.output_tokens = 0
        self.cost_usd = 0.0

    def output(self, value):
        self.outputs = value

    def usage(self, input_tokens, output_tokens, cost_usd):
        if input_tokens < 0 or output_tokens < 0 or cost_usd < 0 or not math.isfinite(cost_usd):
            raise ValueError("Trace usage must be finite and nonnegative")
        self.input_tokens = int(input_tokens)
        self.output_tokens = int(output_tokens)
        self.cost_usd = float(cost_usd)


class Store:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.upload_dir = self.data_dir / "uploads"
        self.upload_dir.mkdir(exist_ok=True)
        self.db_path = self.data_dir / "copilot.sqlite"
        self._initialize()

    @contextmanager
    def connection(self):
        connection = sqlite3.connect(self.db_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=30000")
        try:
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self):
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
            CREATE TABLE IF NOT EXISTS ads (
                ad_id TEXT PRIMARY KEY, ad_name TEXT NOT NULL, campaign TEXT NOT NULL,
                format TEXT NOT NULL CHECK(format IN ('video','image')),
                duration_s INTEGER, hook TEXT NOT NULL, cta TEXT NOT NULL,
                launched_on TEXT NOT NULL, spend REAL NOT NULL CHECK(spend>=0),
                impressions INTEGER NOT NULL CHECK(impressions>=0),
                clicks INTEGER NOT NULL CHECK(clicks>=0),
                purchases INTEGER NOT NULL CHECK(purchases>=0),
                revenue REAL NOT NULL CHECK(revenue>=0),
                CHECK((format='image' AND duration_s IS NULL) OR
                      (format='video' AND duration_s>0))
            );
            CREATE TABLE IF NOT EXISTS conversations (
                id TEXT PRIMARY KEY, title TEXT NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(id),
                role TEXT NOT NULL CHECK(role IN ('user','assistant')), content TEXT NOT NULL,
                created_at TEXT NOT NULL, extra TEXT NOT NULL DEFAULT '{}'
            );
            CREATE INDEX IF NOT EXISTS messages_conversation ON messages(conversation_id,created_at);
            CREATE TABLE IF NOT EXISTS uploads (
                id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(id),
                filename TEXT NOT NULL, storage_name TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('queued','processing','ready','failed')),
                error TEXT, chunks_count INTEGER NOT NULL DEFAULT 0,
                size_bytes INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS uploads_queue ON uploads(status,created_at);
            CREATE INDEX IF NOT EXISTS uploads_conversation ON uploads(conversation_id);
            CREATE TABLE IF NOT EXISTS chunks (
                id TEXT PRIMARY KEY, upload_id TEXT NOT NULL REFERENCES uploads(id),
                ordinal INTEGER NOT NULL, page INTEGER, line_start INTEGER NOT NULL,
                line_end INTEGER NOT NULL, text TEXT NOT NULL,
                UNIQUE(upload_id,ordinal)
            );
            CREATE INDEX IF NOT EXISTS chunks_upload ON chunks(upload_id,ordinal);
            CREATE TABLE IF NOT EXISTS spans (
                id TEXT PRIMARY KEY, trace_id TEXT NOT NULL,
                conversation_id TEXT NOT NULL REFERENCES conversations(id), parent_id TEXT,
                name TEXT NOT NULL, kind TEXT NOT NULL, inputs TEXT NOT NULL,
                outputs TEXT, error TEXT, status TEXT NOT NULL DEFAULT 'running',
                created_at TEXT NOT NULL, latency_ms REAL NOT NULL DEFAULT 0,
                input_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0,
                cost_usd REAL NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS spans_trace ON spans(trace_id,created_at);
            CREATE INDEX IF NOT EXISTS spans_conversation ON spans(conversation_id,created_at);
            """)
            rows = generate_ads()
            columns = tuple(rows[0])
            db.executemany(
                f"INSERT OR IGNORE INTO ads ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})",
                [tuple(row[column] for column in columns) for row in rows],
            )
            db.execute("UPDATE uploads SET status='queued',error=NULL,updated_at=? WHERE status='processing'", (_now(),))
            db.execute("UPDATE spans SET status='interrupted',error='Server stopped before span completed' WHERE status='running'")

    def create_conversation(self) -> dict:
        row = {"id": uuid4().hex, "title": "New conversation", "created_at": _now()}
        with self.connection() as db:
            db.execute("INSERT INTO conversations VALUES (:id,:title,:created_at)", row)
        return row

    def list_conversations(self) -> list[dict]:
        with self.connection() as db:
            return [dict(row) for row in db.execute("SELECT * FROM conversations ORDER BY created_at DESC")]

    def get_conversation(self, id) -> dict | None:
        with self.connection() as db:
            row = db.execute("SELECT * FROM conversations WHERE id=?", (id,)).fetchone()
            return dict(row) if row else None

    def messages(self, conversation_id) -> list[dict]:
        with self.connection() as db:
            return [self._message(row) for row in db.execute("SELECT * FROM messages WHERE conversation_id=? ORDER BY created_at,rowid", (conversation_id,))]

    @staticmethod
    def _message(row):
        result = dict(row)
        extra = json.loads(result.pop("extra"))
        return {**extra, **result}

    def add_message(self, conversation_id, role, content, **extra) -> dict:
        row = {"id": uuid4().hex, "conversation_id": conversation_id, "role": role,
               "content": content, "created_at": _now(), "extra": _json(extra)}
        with self.connection() as db:
            db.execute("INSERT INTO messages VALUES (:id,:conversation_id,:role,:content,:created_at,:extra)", row)
            if role == "user":
                db.execute("UPDATE conversations SET title=? WHERE id=? AND title='New conversation'", (content[:65], conversation_id))
        return self._message(row)

    def query_ads(self, metric="roas", limit=5, start=None, end=None, ad_ids=None,
                  ascending=False, campaign=None, format=None) -> list[dict]:
        if metric not in _METRICS:
            raise ValueError("Unsupported ad metric")
        if not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("Ad query limit must be between 1 and 1000")
        clauses, params = [], []
        for value, operator in ((start, ">="), (end, "<")):
            if value is not None:
                date.fromisoformat(value)
                clauses.append(f"launched_on {operator} ?")
                params.append(value)
        if start and end and start >= end:
            raise ValueError("Date range start must precede end")
        if ad_ids is not None:
            if not ad_ids:
                return []
            if len(ad_ids) > 1000 or any(not isinstance(id, str) for id in ad_ids):
                raise ValueError("Invalid ad selection")
            clauses.append(f"ad_id IN ({','.join('?' for _ in ad_ids)})")
            params.extend(ad_ids)
        if campaign is not None:
            clauses.append("campaign=?")
            params.append(campaign)
        if format is not None:
            if format not in {"image", "video"}:
                raise ValueError("Ad format must be image or video")
            clauses.append("format=?")
            params.append(format)
        if metric in {"roas", "ctr", "cpp"}:
            clauses.append({"roas": "spend>0", "ctr": "impressions>0", "cpp": "purchases>0"}[metric])
        sql = _ADS_SELECT + (" WHERE " + " AND ".join(clauses) if clauses else "")
        sql += f" ORDER BY {metric} {'ASC' if ascending else 'DESC'}, ad_id ASC LIMIT ?"
        params.append(limit)
        with self.connection() as db:
            return [dict(row) for row in db.execute(sql, params)]

    def ad_summary(self) -> dict:
        with self.connection() as db:
            row = dict(db.execute("SELECT COUNT(*) AS count, SUM(spend) AS spend, SUM(revenue) AS revenue, SUM(impressions) AS impressions, SUM(clicks) AS clicks, SUM(purchases) AS purchases FROM ads").fetchone())
        row["roas"] = row["revenue"] / row["spend"] if row["spend"] else None
        row["ctr"] = row["clicks"] / row["impressions"] if row["impressions"] else None
        row["cpp"] = row["spend"] / row["purchases"] if row["purchases"] else None
        return row

    def create_upload(self, conversation_id, filename, content: bytes) -> dict:
        if not self.get_conversation(conversation_id):
            raise ValueError("Conversation does not exist")
        if not content:
            raise ValueError("The uploaded file is empty")
        if len(content) > _MAX_UPLOAD_BYTES:
            raise ValueError("Upload exceeds the 10 MB limit")
        filename = str(filename or "").replace("\\", "/").rsplit("/", 1)[-1]
        filename = re.sub(r"[\x00-\x1f\x7f]", "", filename).strip()[:200]
        suffix = Path(filename).suffix.lower()
        if not filename or suffix not in {".pdf", ".txt"}:
            raise ValueError("Only PDF and UTF-8 text (.txt) files are supported")
        id = uuid4().hex
        storage_name = id + suffix
        path = self.upload_dir / storage_name
        path.write_bytes(content)
        row = {"id": id, "conversation_id": conversation_id, "filename": filename,
               "storage_name": storage_name, "status": "queued", "error": None,
               "chunks_count": 0, "size_bytes": len(content), "created_at": _now(), "updated_at": _now()}
        try:
            with self.connection() as db:
                db.execute("""INSERT INTO uploads VALUES (:id,:conversation_id,:filename,:storage_name,
                    :status,:error,:chunks_count,:size_bytes,:created_at,:updated_at)""", row)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return self._upload_public(row)

    @staticmethod
    def _upload_public(row):
        result = dict(row)
        result.pop("storage_name", None)
        return result

    def list_uploads(self, conversation_id) -> list[dict]:
        with self.connection() as db:
            return [self._upload_public(row) for row in db.execute("SELECT * FROM uploads WHERE conversation_id=? ORDER BY created_at DESC", (conversation_id,))]

    def get_upload(self, id) -> dict | None:
        with self.connection() as db:
            row = db.execute("SELECT * FROM uploads WHERE id=?", (id,)).fetchone()
            return self._upload_public(row) if row else None

    def process_next_upload(self) -> bool:
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            result = db.execute("SELECT * FROM uploads WHERE status='queued' ORDER BY created_at LIMIT 1").fetchone()
            if result is None:
                return False
            upload = dict(result)
            db.execute("UPDATE uploads SET status='processing',updated_at=? WHERE id=?", (_now(), upload["id"]))
        trace_id = uuid4().hex
        try:
            with self.trace_span(upload["conversation_id"], trace_id, "Process upload", "upload",
                                 {"upload_id": upload["id"], "filename": upload["filename"], "size_bytes": upload["size_bytes"]}) as root:
                with self.trace_span(upload["conversation_id"], trace_id, "Extract document", "node",
                                     {"upload_id": upload["id"], "type": Path(upload["filename"]).suffix}, parent_id=root.id) as extraction:
                    data = (self.upload_dir / upload["storage_name"]).read_bytes()
                    pages = self._extract(upload["filename"], data)
                    extraction.output({"pages": len(pages), "characters": sum(len(text) for _, text in pages),
                                       "extracted_pages": [{"page": page, "text": text} for page, text in pages]})
                with self.trace_span(upload["conversation_id"], trace_id, "Chunk document", "node",
                                     {"pages": [{"page": page, "text": text} for page, text in pages]}, parent_id=root.id) as chunking:
                    chunks = self._chunk(pages)
                    if not chunks:
                        raise ValueError("No readable text found. Scanned PDFs need OCR; upload a text-based PDF or UTF-8 .txt file.")
                    chunking.output({"chunks": len(chunks), "passages": chunks,
                                     "locations": [{"page": c["page"], "line_start": c["line_start"], "line_end": c["line_end"]} for c in chunks]})
                with self.trace_span(upload["conversation_id"], trace_id, "Index document", "tool",
                                     {"upload_id": upload["id"], "chunks": chunks}, parent_id=root.id) as indexing:
                    with self.connection() as db:
                        db.execute("DELETE FROM chunks WHERE upload_id=?", (upload["id"],))
                        db.executemany("INSERT INTO chunks VALUES (?,?,?,?,?,?,?)",
                                       [(uuid4().hex, upload["id"], ordinal, item["page"], item["line_start"], item["line_end"], item["text"])
                                        for ordinal, item in enumerate(chunks)])
                        db.execute("UPDATE uploads SET status='ready',chunks_count=?,error=NULL,updated_at=? WHERE id=?", (len(chunks), _now(), upload["id"]))
                    indexing.output({"status": "ready", "chunks_count": len(chunks)})
                root.output({"upload_id": upload["id"], "status": "ready", "chunks_count": len(chunks)})
        except Exception as exc:
            # Parser details can contain internal paths; give users a stable, useful error.
            if isinstance(exc, ValueError):
                error = str(exc)
            else:
                error = "Could not read this file. Ensure it is a valid, unencrypted PDF or UTF-8 text file."
            with self.connection() as db:
                db.execute("UPDATE uploads SET status='failed',error=?,updated_at=? WHERE id=?", (error, _now(), upload["id"]))
        return True

    @staticmethod
    def _extract(filename, content):
        if Path(filename).suffix.lower() == ".txt":
            try:
                text = content.decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise ValueError("Text files must use UTF-8 encoding") from exc
            if "\x00" in text or any(ord(c) < 32 and c not in "\r\n\t" for c in text):
                raise ValueError("This does not appear to be a plain UTF-8 text file")
            pages = [(None, text)]
        else:
            if not content.lstrip().startswith(b"%PDF-"):
                raise ValueError("This file does not contain a valid PDF header")
            reader = PdfReader(BytesIO(content), strict=False)
            if reader.is_encrypted:
                raise ValueError("Encrypted PDFs are not supported. Upload an unencrypted copy.")
            if len(reader.pages) > _MAX_PAGES:
                raise ValueError(f"PDFs are limited to {_MAX_PAGES} pages")
            pages = []
            count = 0
            for i, page in enumerate(reader.pages):
                # A large compressed content stream can expand far past the upload size.
                stream = page.get_contents()
                if stream is not None and len(stream.get_data()) > 10 * 1024 * 1024:
                    raise ValueError("This PDF page is too complex to process safely")
                text = page.extract_text() or ""
                count += len(text)
                if count > _MAX_TEXT_CHARS:
                    raise ValueError("Document text exceeds the 2 million character limit")
                pages.append((i + 1, text))
        if sum(len(text) for _, text in pages) > _MAX_TEXT_CHARS:
            raise ValueError("Document text exceeds the 2 million character limit")
        return pages

    @staticmethod
    def _chunk(pages):
        result = []
        for page, text in pages:
            lines = text.splitlines()
            buffer, first, size = [], 1, 0
            for number, line in enumerate(lines, 1):
                # Hard-wrap exceptionally long lines while retaining the original location.
                pieces = [line[i:i + 1400] for i in range(0, max(1, len(line)), 1400)]
                for piece in pieces:
                    if buffer and (size + len(piece) > 1600 or number - first >= 18):
                        joined = "\n".join(buffer).strip()
                        if joined:
                            result.append({"page": page, "line_start": first, "line_end": last, "text": joined})
                        buffer, size = [], 0
                    if not buffer:
                        first = number
                    buffer.append(piece)
                    size += len(piece) + 1
                    last = number
            if buffer and "\n".join(buffer).strip():
                result.append({"page": page, "line_start": first, "line_end": last, "text": "\n".join(buffer).strip()})
            if len(result) > _MAX_CHUNKS:
                raise ValueError("Document produces too many chunks; split it into smaller files")
        return result

    @staticmethod
    def _citation(row):
        result = dict(row)
        if result["page"]:
            location = f"page {result['page']}, lines {result['line_start']}-{result['line_end']}"
        else:
            location = f"lines {result['line_start']}-{result['line_end']}"
        result["label"] = f"{result['filename']} - {location}"
        result.pop("ordinal", None)
        return result

    def all_chunks(self, conversation_id, limit=100) -> list[dict]:
        if not isinstance(limit, int) or not 1 <= limit <= _MAX_CHUNKS:
            raise ValueError("Invalid chunk limit")
        with self.connection() as db:
            return [self._citation(row) for row in db.execute("""SELECT c.*,u.filename FROM chunks c
                JOIN uploads u ON c.upload_id=u.id WHERE u.conversation_id=? AND u.status='ready'
                ORDER BY u.created_at,c.ordinal LIMIT ?""", (conversation_id, limit))]

    def search_chunks(self, conversation_id, query, limit=8) -> list[dict]:
        if not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("Invalid retrieval limit")
        chunks = self.all_chunks(conversation_id, limit=_MAX_CHUNKS)
        terms = set(_tokens(query))
        if not terms:
            return chunks[:limit]
        counts = [Counter(_tokens(chunk["text"])) for chunk in chunks]
        scored = []
        for index, words in enumerate(counts):
            score = 0.0
            length = max(1, sum(words.values()))
            for term in terms:
                if words[term]:
                    document_frequency = sum(1 for other in counts if other[term])
                    idf = math.log(1 + (len(chunks) + 0.5) / (document_frequency + 0.5))
                    score += idf * words[term] / (words[term] + 0.7 + 0.3 * length / 150)
            if score:
                scored.append((score, index))
        scored.sort(key=lambda pair: (-pair[0], pair[1]))
        return [chunks[index] for _, index in scored[:limit]]

    @contextmanager
    def trace_span(self, conversation_id, trace_id, name, kind, inputs, parent_id=None):
        span = TraceSpan(self, conversation_id, trace_id, name, kind, inputs, parent_id)
        started = time.perf_counter()
        with self.connection() as db:
            db.execute("""INSERT INTO spans (id,trace_id,conversation_id,parent_id,name,kind,inputs,created_at)
                VALUES (?,?,?,?,?,?,?,?)""", (span.id, trace_id, conversation_id, parent_id, name, kind, _json(inputs), _now()))
        error = None
        with _TRACER.start_as_current_span(name, attributes={"copilot.trace_id": trace_id,
                "copilot.conversation_id": conversation_id, "copilot.kind": kind,
                "copilot.span_id": span.id, "copilot.inputs": _json(inputs)}) as otel:
            try:
                yield span
            except BaseException as exc:
                error = str(exc)
                otel.set_status(Status(StatusCode.ERROR, error))
                raise
            finally:
                latency_ms = (time.perf_counter() - started) * 1000
                otel.set_attribute("copilot.outputs", _json(span.outputs))
                otel.set_attribute("gen_ai.usage.input_tokens", span.input_tokens)
                otel.set_attribute("gen_ai.usage.output_tokens", span.output_tokens)
                otel.set_attribute("copilot.cost_usd", span.cost_usd)
                with self.connection() as db:
                    db.execute("""UPDATE spans SET outputs=?,error=?,status=?,latency_ms=?,input_tokens=?,
                        output_tokens=?,cost_usd=? WHERE id=?""", (_json(span.outputs), error,
                        "error" if error else "completed", latency_ms, span.input_tokens,
                        span.output_tokens, span.cost_usd, span.id))

    @staticmethod
    def _span(row):
        result = dict(row)
        result["inputs"] = json.loads(result["inputs"])
        result["outputs"] = json.loads(result["outputs"]) if result["outputs"] is not None else None
        return result

    def get_trace(self, trace_id) -> dict | None:
        with self.connection() as db:
            spans = [self._span(row) for row in db.execute("SELECT * FROM spans WHERE trace_id=? ORDER BY created_at,rowid", (trace_id,))]
        if not spans:
            return None
        roots = [span for span in spans if span["parent_id"] is None]
        return {"trace_id": trace_id, "conversation_id": spans[0]["conversation_id"],
                "spans": spans, "cost_usd": sum(span["cost_usd"] for span in spans),
                "input_tokens": sum(span["input_tokens"] for span in spans),
                "output_tokens": sum(span["output_tokens"] for span in spans),
                "latency_ms": sum(span["latency_ms"] for span in roots)}

    def list_traces(self, conversation_id) -> list[dict]:
        with self.connection() as db:
            roots = [self._span(row) for row in db.execute("SELECT * FROM spans WHERE conversation_id=? AND parent_id IS NULL ORDER BY created_at DESC", (conversation_id,))]
            totals = {row["trace_id"]: dict(row) for row in db.execute("""SELECT trace_id,
                SUM(cost_usd) AS cost_usd,SUM(input_tokens) AS input_tokens,SUM(output_tokens) AS output_tokens
                FROM spans WHERE conversation_id=? GROUP BY trace_id""", (conversation_id,))}
        for root in roots:
            root.update(totals[root["trace_id"]])
        return roots
