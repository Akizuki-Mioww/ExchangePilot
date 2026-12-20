"""Application configuration loaded from environment variables and local .env.

Supports both source execution (`python run.py`) and PyInstaller frozen
distribution (`ExchangePilot.exe`):
- BUNDLE_ROOT: read-only static assets, prompts, verified datasets, and fixtures
  (`sys._MEIPASS` when frozen, repository root when running from source).
- RUNTIME_ROOT: writable directory next to `ExchangePilot.exe` (or repository
  root in source mode) used for optional `.env` and local SQLite database files.
"""

from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parent.parent


def resolve_runtime_paths(
    *,
    frozen: bool | None = None,
    meipass: str | Path | None = None,
    executable: str | Path | None = None,
    repo_root: Path | None = None,
) -> tuple[Path, Path]:
    """Return ``(bundle_root, runtime_root)`` for frozen or source execution."""
    is_frozen = bool(getattr(sys, "frozen", False)) if frozen is None else bool(frozen)
    if is_frozen:
        exec_path = Path(executable if executable is not None else sys.executable).resolve()
        runtime_root = exec_path.parent
        raw_meipass = meipass if meipass is not None else getattr(sys, "_MEIPASS", None)
        bundle_root = Path(raw_meipass).resolve() if raw_meipass is not None else runtime_root
        return bundle_root, runtime_root

    base = (repo_root if repo_root is not None else REPO_ROOT).resolve()
    return base, base


def resolve_db_path(
    raw_db_path: str | Path,
    *,
    runtime_root: Path | None = None,
) -> Path:
    """Resolve SQLite database path relative to ``RUNTIME_ROOT`` unless absolute."""
    raw = Path(raw_db_path)
    if raw.is_absolute():
        return raw
    base = runtime_root if runtime_root is not None else RUNTIME_ROOT
    return (base / raw).resolve()


IS_FROZEN = bool(getattr(sys, "frozen", False))
BUNDLE_ROOT, RUNTIME_ROOT = resolve_runtime_paths(repo_root=REPO_ROOT)

# Read-only bundled resources (always under BUNDLE_ROOT)
BACKEND_DIR = BUNDLE_ROOT / "backend"
DATA_DIR = BUNDLE_ROOT / "data"
FIXTURES_DIR = DATA_DIR / "fixtures"
VERIFIED_DIR = DATA_DIR / "verified"
STATIC_DIR = BACKEND_DIR / "static"
PROMPTS_DIR = BACKEND_DIR / "prompts"

# Writable runtime .env location (always under RUNTIME_ROOT)
ENV_FILE = RUNTIME_ROOT / ".env"

# Load local .env if present (never override explicit environment variables)
load_dotenv(ENV_FILE, override=False)

DEFAULT_DB_REL_PATH = (
    "runtime_data/exchangepilot.db" if IS_FROZEN else "backend/database/exchangepilot.db"
)


class Settings(BaseSettings):
    """Runtime settings for ExchangePilot deterministic pipeline."""

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "ExchangePilot"
    app_version: str = "1.0.0"
    exchangepilot_env: str = Field(default="development", alias="EXCHANGEPILOT_ENV")
    exchangepilot_host: str = Field(default="127.0.0.1", alias="EXCHANGEPILOT_HOST")
    exchangepilot_port: int = Field(default=8000, alias="EXCHANGEPILOT_PORT")
    exchangepilot_db_path: str = Field(
        default=DEFAULT_DB_REL_PATH,
        alias="EXCHANGEPILOT_DB_PATH",
    )
    exchangepilot_load_fixtures: bool = Field(
        default=True,
        alias="EXCHANGEPILOT_LOAD_FIXTURES",
    )

    # Runtime AI API settings (never hardcoded; optional with full no-key degradation)
    deepseek_api_key: str | None = Field(default=None, alias="DEEPSEEK_API_KEY")
    deepseek_base_url: str | None = Field(default=None, alias="DEEPSEEK_BASE_URL")
    deepseek_model: str | None = Field(default=None, alias="DEEPSEEK_MODEL")
    deepseek_timeout_seconds: float | None = Field(default=None, alias="DEEPSEEK_TIMEOUT_SECONDS")

    llm_api_key: str | None = Field(default=None, alias="LLM_API_KEY")
    llm_base_url: str = Field(
        default="https://api.deepseek.com",
        alias="LLM_BASE_URL",
    )
    llm_model: str = Field(default="deepseek-flash", alias="LLM_MODEL")
    llm_timeout_seconds: float = Field(default=60.0, alias="LLM_TIMEOUT_SECONDS")

    # Compliant single-notice fetch settings (hard-limited to MAX_FETCH_ITEMS = 1)
    public_fetch_allowed_domains: str = Field(
        default="",
        alias="EXCHANGEPILOT_PUBLIC_FETCH_ALLOWED_DOMAINS",
    )
    jwxt_entry_url: str = Field(
        default="https://jwxt.sysu.edu.cn/",
        alias="EXCHANGEPILOT_JWXT_ENTRY_URL",
    )

    def resolved_allowed_fetch_domains(self) -> tuple[str, ...]:
        """Return normalized allowed domain suffixes (always includes sysu.edu.cn)."""
        domains: list[str] = ["sysu.edu.cn"]
        raw = (self.public_fetch_allowed_domains or "").strip()
        if raw:
            for item in raw.split(","):
                cleaned = item.strip().lower().lstrip("*").lstrip(".")
                if cleaned and cleaned not in domains:
                    domains.append(cleaned)
        return tuple(domains)

    @property
    def resolved_db_path(self) -> Path:
        return resolve_db_path(self.exchangepilot_db_path, runtime_root=RUNTIME_ROOT)

    def resolved_llm_model(self, runtime_model: str | None = None) -> str:
        """Resolve effective model name consistent with DeepSeekClient priority."""
        return (
            (runtime_model or "").strip()
            or (self.deepseek_model or "").strip()
            or (self.llm_model or "").strip()
            or "deepseek-flash"
        )

    def has_configured_llm_key(self, runtime_api_key: str | None = None) -> bool:
        """Return True if a runtime key, DEEPSEEK_API_KEY, or LLM_API_KEY is non-empty."""
        candidate = (
            (runtime_api_key or "").strip()
            or (self.deepseek_api_key or "").strip()
            or (self.llm_api_key or "").strip()
        )
        return bool(candidate)

    def runtime_mode_summary(
        self,
        runtime_api_key: str | None = None,
        runtime_model: str | None = None,
    ) -> dict[str, object]:
        """Return sanitized runtime status metadata (never exposes secret keys)."""
        has_key = self.has_configured_llm_key(runtime_api_key)
        return {
            "ai_online": has_key,
            "mode": "ONLINE_AI" if has_key else "NO_KEY_DEMO",
            "mode_label": "在线 AI 模式" if has_key else "无 Key 样例模式",
            "model": self.resolved_llm_model(runtime_model) if has_key else None,
            "disclaimer": "系统只提供资格核验与决策辅助，不代表学校官方审核结果，不预测最终录取概率。",
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
