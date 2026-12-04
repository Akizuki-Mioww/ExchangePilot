"""Shared pytest fixtures using isolated temporary SQLite databases and no-key defaults."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.config import get_settings
from backend.database import seed_database


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Configure an isolated temp SQLite DB and ensure no LLM_API_KEY leaks from host .env."""
    db_path = tmp_path / "test_exchangepilot.db"
    monkeypatch.setenv("EXCHANGEPILOT_DB_PATH", str(db_path))
    monkeypatch.setenv("EXCHANGEPILOT_LOAD_FIXTURES", "true")
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    monkeypatch.setenv("VISION_API_KEY", "")
    get_settings.cache_clear()
    seed_database(db_path=db_path, include_fixtures=True)
    yield db_path
    get_settings.cache_clear()


@pytest.fixture()
def client(isolated_env: Path) -> TestClient:
    """Return a FastAPI TestClient wired to the isolated database."""
    from backend.main import create_app

    app = create_app()
    with TestClient(app) as test_client:
        yield test_client
