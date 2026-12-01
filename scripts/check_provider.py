"""Safe key/model smoke test. Never print provider exception strings."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend.config import Settings
from google import genai
from google.genai import types


def main():
    settings = Settings.from_env()
    if not settings.gemini_api_key:
        print("GEMINI_API_KEY is missing from local .env")
        return 1
    client = genai.Client(api_key=settings.gemini_api_key, http_options=types.HttpOptions(timeout=20000))
    try:
        result = client.models.generate_content(model=settings.gemini_model, contents="Reply with OK.")
        print("Gemini connection:", "PASS" if result.text else "empty response", "model:", settings.gemini_model)
        return 0 if result.text else 1
    except Exception as exc:
        print("Gemini connection: FAIL; error type:", type(exc).__name__, "HTTP code:", getattr(exc, "code", "unavailable"))
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
