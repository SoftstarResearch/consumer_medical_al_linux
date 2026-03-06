"""
consumer_medical_ai/core/settings.py
Centralised, typed application settings loaded from .env / environment variables.
Supports Linux, macOS, and Windows — platform detected at runtime.
"""

from __future__ import annotations
import sys
import shutil
from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


BASE_DIR = Path(__file__).resolve().parent.parent


def _default_tesseract_cmd() -> str:
    """Return the default Tesseract binary path for the current platform."""
    if sys.platform == "win32":
        return r"C:\Program Files\Tesseract-OCR\tesseract.exe"
    # Linux / macOS: prefer the system PATH binary
    found = shutil.which("tesseract")
    return found or "/usr/bin/tesseract"


def _default_poppler_path() -> str:
    """
    Return the Poppler bin directory.
    On Linux/macOS pdf2image finds pdftoppm via PATH automatically —
    passing an empty string tells pdf2image to use PATH discovery.
    On Windows we bundle Poppler under tools/poppler/bin.
    """
    if sys.platform == "win32":
        return str(BASE_DIR / "tools" / "poppler" / "bin")
    return ""   # empty → pdf2image uses PATH on Linux/macOS


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Application ────────────────────────────────────────────────────────
    app_name: str      = "Consumer Medical AI"
    app_version: str   = "0.1.0"
    debug: bool        = False
    secret_key: str    = Field(default="change-me-in-production-32-chars-min")
    api_port: int      = 8000

    # ── Database ───────────────────────────────────────────────────────────
    database_url: str  = f"sqlite:///{BASE_DIR / 'data' / 'medical_ai.db'}"

    # ── LLM / Ollama (CPU-only) ────────────────────────────────────────────
    ollama_base_url: str   = "http://localhost:11434"
    llm_model: str         = "phi3"      # fast on CPU; change to mistral for quality
    llm_max_tokens: int    = 1024        # lower = faster on CPU
    llm_temperature: float = 0.1
    ollama_num_gpu: int    = 0           # 0 = CPU-only, no GPU offload
    ollama_num_thread: int = 0           # 0 = auto-detect CPU core count

    # ── OCR ───────────────────────────────────────────────────────────────
    # Auto-detected per platform; override in .env if needed
    tesseract_cmd: str = Field(default_factory=_default_tesseract_cmd)
    poppler_path: str  = Field(default_factory=_default_poppler_path)

    # ── Storage ────────────────────────────────────────────────────────────
    upload_dir: Path   = BASE_DIR / "data" / "uploads"
    letter_dir: Path   = BASE_DIR / "data" / "letters"
    temp_dir: Path     = BASE_DIR / "data" / "temp"
    chroma_dir: Path   = BASE_DIR / "data" / "chroma"

    # ── External APIs ─────────────────────────────────────────────────────
    cms_api_base: str        = "https://data.cms.gov/data-api/v1"
    fair_health_api_key: str = ""

    # ── Auth ──────────────────────────────────────────────────────────────
    access_token_expire_minutes: int = 480
    algorithm: str = "HS256"

    def ensure_dirs(self) -> None:
        """Create all required data directories."""
        for d in [self.upload_dir, self.letter_dir, self.temp_dir, self.chroma_dir,
                  BASE_DIR / "data", BASE_DIR / "logs"]:
            Path(d).mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    s = Settings()
    s.ensure_dirs()
    return s
