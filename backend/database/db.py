"""SQLite connection management, schema creation, and project repository helpers."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.config import get_settings
from backend.schemas import ProjectRecord

CREATE_PROJECTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS projects (
    project_id TEXT PRIMARY KEY,
    university TEXT NOT NULL,
    project_name TEXT,
    country_region TEXT NOT NULL,
    project_type TEXT NOT NULL,
    academic_term TEXT NOT NULL,
    eligible_students TEXT,
    gpa_requirement TEXT,
    language_requirements TEXT,
    application_deadline TEXT,
    language_deadline TEXT,
    required_documents TEXT,
    source_url TEXT,
    application_status TEXT NOT NULL,
    allow_late_language TEXT NOT NULL,
    exchange_period TEXT,
    is_historical_batch TEXT NOT NULL,
    conflict_note TEXT,
    evidence TEXT NOT NULL,
    missing_reasons TEXT NOT NULL DEFAULT '{}',
    verification_status TEXT NOT NULL,
    verified_at TEXT,
    is_demo_fixture INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
"""


def _resolve_db_path(db_path: Path | str | None = None) -> Path:
    if db_path is not None:
        return Path(db_path)
    return get_settings().resolved_db_path


def get_connection(db_path: Path | str | None = None) -> sqlite3.Connection:
    """Open a SQLite connection with row_factory enabled."""
    target = _resolve_db_path(db_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target))
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path | str | None = None) -> Path:
    """Create database file and core tables if they do not exist."""
    target = _resolve_db_path(db_path)
    with get_connection(target) as conn:
        conn.execute(CREATE_PROJECTS_TABLE_SQL)
        conn.commit()
    return target


def _json_dumps(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False)


def _json_loads(raw: str | None) -> Any:
    if raw is None or raw == "":
        return None
    return json.loads(raw)


def _row_to_project(row: sqlite3.Row) -> ProjectRecord:
    payload = {
        "project_id": row["project_id"],
        "university": row["university"],
        "project_name": row["project_name"],
        "country_region": row["country_region"],
        "project_type": row["project_type"],
        "academic_term": row["academic_term"],
        "eligible_students": _json_loads(row["eligible_students"]),
        "gpa_requirement": _json_loads(row["gpa_requirement"]),
        "language_requirements": _json_loads(row["language_requirements"]),
        "application_deadline": row["application_deadline"],
        "language_deadline": row["language_deadline"],
        "required_documents": _json_loads(row["required_documents"]),
        "source_url": row["source_url"],
        "application_status": row["application_status"],
        "allow_late_language": row["allow_late_language"],
        "exchange_period": _json_loads(row["exchange_period"]),
        "is_historical_batch": row["is_historical_batch"],
        "conflict_note": row["conflict_note"],
        "evidence": _json_loads(row["evidence"]) or {},
        "missing_reasons": _json_loads(row["missing_reasons"]) or {},
        "verification_status": row["verification_status"],
        "verified_at": row["verified_at"],
        "is_demo_fixture": bool(row["is_demo_fixture"]),
        "is_session_only": False,
    }
    return ProjectRecord.model_validate(payload)


def upsert_project(project: ProjectRecord, db_path: Path | str | None = None) -> None:
    """Insert or update a ProjectRecord in SQLite."""
    data = project.model_dump(mode="json")
    now_iso = datetime.now(timezone.utc).isoformat()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO projects (
                project_id, university, project_name, country_region, project_type,
                academic_term, eligible_students, gpa_requirement, language_requirements,
                application_deadline, language_deadline, required_documents, source_url,
                application_status, allow_late_language, exchange_period,
                is_historical_batch, conflict_note, evidence, missing_reasons,
                verification_status, verified_at, is_demo_fixture, updated_at
            ) VALUES (
                :project_id, :university, :project_name, :country_region, :project_type,
                :academic_term, :eligible_students, :gpa_requirement, :language_requirements,
                :application_deadline, :language_deadline, :required_documents, :source_url,
                :application_status, :allow_late_language, :exchange_period,
                :is_historical_batch, :conflict_note, :evidence, :missing_reasons,
                :verification_status, :verified_at, :is_demo_fixture, :updated_at
            )
            ON CONFLICT(project_id) DO UPDATE SET
                university = excluded.university,
                project_name = excluded.project_name,
                country_region = excluded.country_region,
                project_type = excluded.project_type,
                academic_term = excluded.academic_term,
                eligible_students = excluded.eligible_students,
                gpa_requirement = excluded.gpa_requirement,
                language_requirements = excluded.language_requirements,
                application_deadline = excluded.application_deadline,
                language_deadline = excluded.language_deadline,
                required_documents = excluded.required_documents,
                source_url = excluded.source_url,
                application_status = excluded.application_status,
                allow_late_language = excluded.allow_late_language,
                exchange_period = excluded.exchange_period,
                is_historical_batch = excluded.is_historical_batch,
                conflict_note = excluded.conflict_note,
                evidence = excluded.evidence,
                missing_reasons = excluded.missing_reasons,
                verification_status = excluded.verification_status,
                verified_at = excluded.verified_at,
                is_demo_fixture = excluded.is_demo_fixture,
                updated_at = excluded.updated_at
            """,
            {
                "project_id": data["project_id"],
                "university": data["university"],
                "project_name": data.get("project_name"),
                "country_region": data["country_region"],
                "project_type": data["project_type"],
                "academic_term": data["academic_term"],
                "eligible_students": _json_dumps(data.get("eligible_students")),
                "gpa_requirement": _json_dumps(data.get("gpa_requirement")),
                "language_requirements": _json_dumps(data.get("language_requirements")),
                "application_deadline": data.get("application_deadline"),
                "language_deadline": data.get("language_deadline"),
                "required_documents": _json_dumps(data.get("required_documents")),
                "source_url": data.get("source_url"),
                "application_status": data["application_status"],
                "allow_late_language": data["allow_late_language"],
                "exchange_period": _json_dumps(data.get("exchange_period")),
                "is_historical_batch": data["is_historical_batch"],
                "conflict_note": data.get("conflict_note"),
                "evidence": _json_dumps(data.get("evidence") or {}) or "{}",
                "missing_reasons": _json_dumps(data.get("missing_reasons") or {}) or "{}",
                "verification_status": data["verification_status"],
                "verified_at": data.get("verified_at"),
                "is_demo_fixture": 1 if data.get("is_demo_fixture") else 0,
                "updated_at": now_iso,
            },
        )
        conn.commit()


def count_projects(db_path: Path | str | None = None) -> int:
    """Return total project count in SQLite."""
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM projects").fetchone()
        return int(row["cnt"]) if row else 0


def get_project_by_id(
    project_id: str,
    db_path: Path | str | None = None,
) -> ProjectRecord | None:
    """Fetch one project by project_id."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM projects WHERE project_id = ?",
            (project_id,),
        ).fetchone()
    if row is None:
        return None
    return _row_to_project(row)


def query_projects(
    *,
    region: str | None = None,
    college: str | None = None,
    project_type: str | None = None,
    application_status: str | None = None,
    is_historical_batch: str | None = None,
    academic_term: str | None = None,
    keyword: str | None = None,
    project_ids: list[str] | None = None,
    db_path: Path | str | None = None,
) -> list[ProjectRecord]:
    """Query projects with deterministic filters."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM projects ORDER BY is_historical_batch ASC, project_id ASC"
        ).fetchall()

    records = [_row_to_project(r) for r in rows]
    filtered: list[ProjectRecord] = []

    for item in records:
        if project_ids is not None and item.project_id not in project_ids:
            continue
        if region and region.strip() and region.strip() not in item.country_region:
            continue
        if project_type and project_type.strip() and item.project_type.value != project_type.strip():
            continue
        if (
            application_status
            and application_status.strip()
            and item.application_status.value != application_status.strip()
        ):
            continue
        if (
            is_historical_batch
            and is_historical_batch.strip()
            and item.is_historical_batch.value != is_historical_batch.strip()
        ):
            continue
        if (
            academic_term
            and academic_term.strip()
            and academic_term.strip() not in item.academic_term
        ):
            continue
        if college and college.strip():
            c = college.strip()
            rule = item.eligible_students
            if rule is not None and not rule.all_colleges and rule.colleges:
                if not any(c in allowed or allowed in c for allowed in rule.colleges):
                    continue
        if keyword and keyword.strip():
            kw = keyword.strip().lower()
            haystack = " ".join(
                filter(
                    None,
                    [
                        item.project_id,
                        item.university,
                        item.project_name,
                        item.country_region,
                        item.academic_term,
                        item.conflict_note,
                    ],
                )
            ).lower()
            if kw not in haystack:
                continue
        filtered.append(item)

    return filtered
