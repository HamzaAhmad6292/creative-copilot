"""Explicit application configuration; secrets never enter browser responses."""
from dataclasses import dataclass, field
from datetime import date
import os
import tempfile
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    data_dir: Path = field(default_factory=lambda: ROOT / "data")
    provider: str = "gemini"
    gemini_api_key: str = field(default="", repr=False)
    gemini_model: str = "gemini-3.1-flash-lite"
    reference_date: date = field(default_factory=date.today)
    max_upload_bytes: int = 10 * 1024 * 1024
    input_cost_per_million: float = 0.25
    output_cost_per_million: float = 1.50
    ephemeral_preview: bool = False

    def __post_init__(self):
        object.__setattr__(self, "data_dir", Path(self.data_dir).resolve())
        if self.provider not in {"gemini", "demo"}:
            raise ValueError("COPILOT_PROVIDER must be gemini or demo")

    @classmethod
    def from_env(cls):
        load_dotenv(ROOT / ".env", override=False)
        configured_date = os.getenv("COPILOT_REFERENCE_DATE", "").strip()
        ephemeral = os.getenv("VERCEL") == "1"
        path = Path(os.getenv("COPILOT_DATA_DIR", str(ROOT / "data")))
        return cls(
            data_dir=Path(tempfile.gettempdir()) / "creative-copilot-preview" if ephemeral else path if path.is_absolute() else ROOT / path,
            provider=os.getenv("COPILOT_PROVIDER", "gemini").strip().lower(),
            gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite"),
            reference_date=date.fromisoformat(configured_date) if configured_date else date.today(),
            input_cost_per_million=float(os.getenv("LLM_INPUT_COST_PER_MILLION", "0.25")),
            output_cost_per_million=float(os.getenv("LLM_OUTPUT_COST_PER_MILLION", "1.50")),
            ephemeral_preview=ephemeral,
            max_upload_bytes=(3 if ephemeral else 10) * 1024 * 1024,
        )
