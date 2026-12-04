"""Shared helpers for API routers."""

from __future__ import annotations

from backend.database import query_projects
from backend.schemas import ProjectRecord


def load_target_projects(
    *,
    project_ids: list[str] | None = None,
    session_projects: list[ProjectRecord] | None = None,
) -> list[ProjectRecord]:
    """Load DB projects and merge ephemeral session projects without mutating SQLite."""
    db_projects = query_projects()
    merged_map: dict[str, ProjectRecord] = {p.project_id: p for p in db_projects}

    for sp in session_projects or []:
        tagged = sp.model_copy(deep=True)
        tagged.is_session_only = True
        merged_map[tagged.project_id] = tagged

    all_projects = list(merged_map.values())
    if project_ids is not None:
        id_set = set(project_ids)
        return [p for p in all_projects if p.project_id in id_set]
    return all_projects
