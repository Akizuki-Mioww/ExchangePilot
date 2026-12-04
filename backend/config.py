"""Application configuration loaded from environment variables and local .env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
DATA_DIR = REPO_ROOT / "data"
FIXTURES_DIR = DATA_DIR / "fixtures"
VERIFIED_DIR = DATA_DIR / "verified"
STATIC_DIR = BACKEND_DIR / "static"
PROMPTS_DIR = BACKEND_DIR / "prompts"

# Load local .env if present (never override explicit environment variables)
load_dotenv(REPO_ROOT / ".env", override=False)


class Settings(BaseSettings):
    """Runtime settings for ExchangePilot P0 deterministic pipeline."""

    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "ExchangePilot"
    app_version: str = "0.1.0-p0"
    exchangepilot_env: str = Field(default="development", alias="EXCHANGEPILOT_ENV")
    exchangepilot_host: str = Field(default="127.0.0.1", alias="EXCHANGEPILOT_HOST")
    exchangepilot_port: int = Field(default=8000, alias="EXCHANGEPILOT_PORT")
    exchangepilot_db_path: str = Field(
        default="backend/database/exchangepilot.db",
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

    @property
    def resolved_db_path(self) -> Path:
        raw = Path(self.exchangepilot_db_path)
        if raw.is_absolute():
            return raw
        return (REPO_ROOT / raw).resolve()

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
