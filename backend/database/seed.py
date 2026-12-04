"""Database seed loader for verified datasets and built-in demo fixtures."""

from __future__ import annotations

import json
from pathlib import Path

from backend.config import FIXTURES_DIR, VERIFIED_DIR, get_settings
from backend.database.db import count_projects, init_db, upsert_project
from backend.schemas import ParseNoticeResponse, ProjectRecord, StudentProfile


def _load_projects_from_json(path: Path) -> list[ProjectRecord]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else [raw]
    return [ProjectRecord.model_validate(item) for item in items]


def seed_database(
    db_path: Path | str | None = None,
    *,
    include_fixtures: bool | None = None,
) -> dict[str, int]:
    """Import verified JSON files (if any) and fixture sample projects into SQLite."""
    init_db(db_path)
    settings = get_settings()
    should_load_fixtures = (
        settings.exchangepilot_load_fixtures
        if include_fixtures is None
        else include_fixtures
    )

    verified_loaded = 0
    if VERIFIED_DIR.exists():
        for json_file in sorted(VERIFIED_DIR.glob("*.json")):
            for record in _load_projects_from_json(json_file):
                upsert_project(record, db_path=db_path)
                verified_loaded += 1

    fixtures_loaded = 0
    sample_file = FIXTURES_DIR / "sample_projects.json"
    if should_load_fixtures and sample_file.exists():
        # In P0, load fixtures when DB has no verified records (or always if requested)
        if verified_loaded == 0 or include_fixtures is True:
            for record in _load_projects_from_json(sample_file):
                upsert_project(record, db_path=db_path)
                fixtures_loaded += 1

    return {
        "verified_loaded": verified_loaded,
        "fixtures_loaded": fixtures_loaded,
        "total_projects": count_projects(db_path=db_path),
    }


def ensure_database_ready(db_path: Path | str | None = None) -> dict[str, int]:
    """Ensure SQLite tables exist and seed initial records if empty."""
    init_db(db_path)
    if count_projects(db_path=db_path) == 0:
        return seed_database(db_path=db_path)
    return {
        "verified_loaded": 0,
        "fixtures_loaded": 0,
        "total_projects": count_projects(db_path=db_path),
    }


def load_default_profile() -> StudentProfile:
    """Load default Lingnan Finance sophomore demo profile from data/fixtures."""
    profile_path = FIXTURES_DIR / "default_profile.json"
    raw = json.loads(profile_path.read_text(encoding="utf-8"))
    return StudentProfile.model_validate(raw)


def load_sample_notice_text() -> str:
    """Load plain-text sample exchange notice for View 2 demo."""
    notice_path = FIXTURES_DIR / "sample_notice.txt"
    return notice_path.read_text(encoding="utf-8")


def load_cached_sample_parse_result() -> ParseNoticeResponse:
    """Load explicitly labeled cached sample parse result for no-key demo."""
    result_path = FIXTURES_DIR / "sample_parse_result.json"
    raw = json.loads(result_path.read_text(encoding="utf-8"))
    return ParseNoticeResponse.model_validate(raw)
