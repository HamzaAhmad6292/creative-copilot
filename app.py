"""Vercel ASGI entrypoint. The UI is built by its own Vite service."""
from backend.api import create_app

app = create_app(serve_frontend=False)
