"""SQLite persistence layer for ExchangePilot project knowledge base."""

from backend.database.db import (
    count_projects,
    get_connection,
    get_project_by_id,
    init_db,
    query_projects,
    upsert_project,
)
from backend.database.seed import (
    ensure_database_ready,
    load_cached_sample_parse_result,
    load_default_profile,
    load_sample_notice_text,
    seed_database,
)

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
