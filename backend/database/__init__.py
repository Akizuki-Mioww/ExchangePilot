"""SQLite persistence layer for ExchangePilot project knowledge base."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from backend.database.db import (
    count_projects,
    get_connection,
    get_project_by_id,
    init_db,
    query_projects,
    upsert_project,
)

if TYPE_CHECKING:
    from backend.database.seed import (
        ensure_database_ready,
        load_cached_sample_parse_result,
        load_default_profile,
        load_sample_notice_text,
        seed_database,
    )

_SEED_EXPORTS = frozenset(
    {
        "ensure_database_ready",
        "load_cached_sample_parse_result",
        "load_default_profile",
        "load_sample_notice_text",
        "seed_database",
    }
)


def __getattr__(name: str) -> Any:
    """Lazily re-export seed helpers so `python -m backend.database.seed` emits no runpy RuntimeWarning."""
    if name in _SEED_EXPORTS:
        from backend.database import seed as _seed

        return getattr(_seed, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | _SEED_EXPORTS)


__all__ = [
    "count_projects",
    "ensure_database_ready",
    "get_connection",
    "get_project_by_id",
    "init_db",
    "load_cached_sample_parse_result",
    "load_default_profile",
    "load_sample_notice_text",
    "query_projects",
    "seed_database",
    "upsert_project",
]
