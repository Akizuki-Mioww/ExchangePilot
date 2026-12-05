"""Database seed loader, validation, and CLI rebuild entrypoint for ExchangePilot.

CLI usage examples:
  python -m backend.database.seed --reset
  python -m backend.database.seed --reset --no-fixtures
  python -m backend.database.seed --reset --include-fixtures
  python -m backend.database.seed --validate-only
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from backend.config import FIXTURES_DIR, VERIFIED_DIR, get_settings
from backend.database.db import count_projects, get_connection, init_db, upsert_project
from backend.schemas import ParseNoticeResponse, ProjectRecord, StudentProfile


@dataclass
class VerifiedRecordValidationItem:
    """Validation outcome for one record (or malformed file) in data/verified/*.json."""

    source_file: str
    record_index: int
    project_id: str | None
    university: str | None
    passed: bool
    schema_ok: bool
    evidence_passed: bool | None = None
    coverage_ratio: float | None = None
    verified_count: int = 0
    missing_annotated_count: int = 0
    unverified_count: int = 0
    conflict_count: int = 0
    unverified_fields: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass
class VerifiedValidationReport:
    """Aggregate validation summary across all JSON files in data/verified/."""

    verified_dir: str
    files_checked: int
    total_records: int
    passed_records: int
    failed_records: int
    passed: bool
    items: list[VerifiedRecordValidationItem] = field(default_factory=list)


def _iter_verified_project_files(target_dir: Path) -> list[Path]:
    """List verified project JSON files while skipping evaluation manifests."""
    if not target_dir.exists():
        return []
    return [
        path
        for path in sorted(target_dir.glob("*.json"))
        if not path.name.startswith("eval_manifest")
    ]


def _load_projects_from_json(path: Path) -> list[ProjectRecord]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else [raw]
    return [ProjectRecord.model_validate(item) for item in items]


def _clear_projects_table(db_path: Path | str | None = None) -> int:
    """Delete all rows from the projects table (used by --reset)."""
    with get_connection(db_path) as conn:
        cursor = conn.execute("DELETE FROM projects")
        deleted = cursor.rowcount if cursor.rowcount is not None and cursor.rowcount >= 0 else 0
        conn.commit()
    return deleted


def validate_verified_datasets(
    verified_dir: Path | str | None = None,
) -> VerifiedValidationReport:
    """Validate data/verified/*.json against ProjectRecord schema and evidence coverage.

    Never modifies or initializes the SQLite database.
    """
    # Lazy import avoids circular imports with backend.ai.extractor -> backend.database.seed
    from backend.ai.evidence import verify_project_evidence

    target_dir = Path(verified_dir) if verified_dir is not None else VERIFIED_DIR
    json_files = _iter_verified_project_files(target_dir)

    items: list[VerifiedRecordValidationItem] = []
    seen_project_ids: dict[str, str] = {}
    passed_records = 0
    failed_records = 0

    for json_file in json_files:
        try:
            raw: Any = json.loads(json_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            failed_records += 1
            items.append(
                VerifiedRecordValidationItem(
                    source_file=json_file.name,
                    record_index=0,
                    project_id=None,
                    university=None,
                    passed=False,
                    schema_ok=False,
                    errors=[f"JSON 解析失败：{exc}"],
                )
            )
            continue

        if isinstance(raw, list):
            raw_entries = raw
        elif isinstance(raw, dict):
            raw_entries = [raw]
        else:
            failed_records += 1
            items.append(
                VerifiedRecordValidationItem(
                    source_file=json_file.name,
                    record_index=0,
                    project_id=None,
                    university=None,
                    passed=False,
                    schema_ok=False,
                    errors=[f"JSON 顶层必须是对象或对象数组（实际类型：{type(raw).__name__}）"],
                )
            )
            continue

        for idx, entry in enumerate(raw_entries, start=1):
            raw_pid = str(entry.get("project_id")) if isinstance(entry, dict) and entry.get("project_id") else None
            raw_univ = str(entry.get("university")) if isinstance(entry, dict) and entry.get("university") else None

            try:
                record = ProjectRecord.model_validate(entry)
            except ValidationError as exc:
                failed_records += 1
                err_msgs = [
                    f"{'.'.join(str(p) for p in err.get('loc', ()))}: {err.get('msg', '')}"
                    for err in exc.errors()
                ]
                items.append(
                    VerifiedRecordValidationItem(
                        source_file=json_file.name,
                        record_index=idx,
                        project_id=raw_pid,
                        university=raw_univ,
                        passed=False,
                        schema_ok=False,
                        errors=[f"ProjectRecord Schema 校验失败：{'; '.join(err_msgs)}"],
                    )
                )
                continue

            errors: list[str] = []
            if record.project_id in seen_project_ids:
                errors.append(
                    f"重复的 project_id（此前已出现在 {seen_project_ids[record.project_id]}）"
                )
            else:
                seen_project_ids[record.project_id] = json_file.name

            ev_report = verify_project_evidence(record)
            unverified_fields = [
                ev_item.field_path for ev_item in ev_report.items if ev_item.status == "UNVERIFIED"
            ]
            if not ev_report.passed:
                errors.append(
                    f"证据覆盖率未达 100%（{ev_report.coverage_ratio * 100:.1f}%），"
                    f"未核实字段：{', '.join(unverified_fields)}"
                )

            ok = not errors
            if ok:
                passed_records += 1
            else:
                failed_records += 1

            items.append(
                VerifiedRecordValidationItem(
                    source_file=json_file.name,
                    record_index=idx,
                    project_id=record.project_id,
                    university=record.university,
                    passed=ok,
                    schema_ok=True,
                    evidence_passed=ev_report.passed,
                    coverage_ratio=ev_report.coverage_ratio,
                    verified_count=ev_report.verified_count,
                    missing_annotated_count=ev_report.missing_annotated_count,
                    unverified_count=ev_report.unverified_count,
                    conflict_count=ev_report.conflict_count,
                    unverified_fields=unverified_fields,
                    errors=errors,
                )
            )

    return VerifiedValidationReport(
        verified_dir=str(target_dir),
        files_checked=len(json_files),
        total_records=len(items),
        passed_records=passed_records,
        failed_records=failed_records,
        passed=(failed_records == 0),
        items=items,
    )


def format_validation_report(report: VerifiedValidationReport) -> str:
    """Format VerifiedValidationReport into a readable per-record CLI summary."""
    lines = [
        f"已核验数据校验目录：{report.verified_dir}",
        f"扫描 JSON 文件数：{report.files_checked} | 总记录数：{report.total_records}",
    ]
    if report.total_records == 0:
        lines.append("（未发现任何 *.json 项目记录，无需写入数据库。）")
    else:
        for item in report.items:
            tag = "PASS" if item.passed else "FAIL"
            pid = item.project_id or f"<#{item.record_index}>"
            univ = item.university or "未知院校"
            if item.schema_ok and item.coverage_ratio is not None:
                cov = f"{item.coverage_ratio * 100:.1f}%"
                detail = (
                    f"覆盖率 {cov}（原文 {item.verified_count} / 缺失标注 {item.missing_annotated_count} "
                    f"/ 未核实 {item.unverified_count} / 冲突 {item.conflict_count}）"
                )
            else:
                detail = "Schema/JSON 校验失败"
            lines.append(f"  [{tag}] {item.source_file}#{item.record_index} | {pid} | {univ} | {detail}")
            for err in item.errors:
                lines.append(f"         -> {err}")

    status_text = "全部通过" if report.passed else "存在失败项"
    lines.append(
        f"校验汇总：{status_text}（通过 {report.passed_records} / 失败 {report.failed_records}）"
    )
    return "\n".join(lines)


def seed_database(
    db_path: Path | str | None = None,
    *,
    include_fixtures: bool | None = None,
    reset: bool = False,
    verified_dir: Path | str | None = None,
    fixtures_dir: Path | str | None = None,
) -> dict[str, int]:
    """Import verified JSON files (if any) and fixture sample projects into SQLite."""
    settings = get_settings()
    should_load_fixtures = (
        settings.exchangepilot_load_fixtures
        if include_fixtures is None
        else include_fixtures
    )

    target_verified_dir = Path(verified_dir) if verified_dir is not None else VERIFIED_DIR
    target_fixtures_dir = Path(fixtures_dir) if fixtures_dir is not None else FIXTURES_DIR

    # Parse all target JSON files before modifying the DB so --reset never wipes on invalid input
    verified_records: list[ProjectRecord] = []
    for json_file in _iter_verified_project_files(target_verified_dir):
        verified_records.extend(_load_projects_from_json(json_file))

    fixture_records: list[ProjectRecord] = []
    sample_file = target_fixtures_dir / "sample_projects.json"
    if should_load_fixtures and sample_file.exists():
        # In P0, load fixtures when DB has no verified records (or always if requested)
        if len(verified_records) == 0 or include_fixtures is True:
            fixture_records.extend(_load_projects_from_json(sample_file))

    init_db(db_path)
    if reset:
        _clear_projects_table(db_path=db_path)

    for record in verified_records:
        upsert_project(record, db_path=db_path)

    for record in fixture_records:
        upsert_project(record, db_path=db_path)

    return {
        "verified_loaded": len(verified_records),
        "fixtures_loaded": len(fixture_records),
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


def _build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="ExchangePilot SQLite 项目库重建导入与 data/verified 证据校验工具",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="清空 projects 表后重新导入 data/verified/*.json（及按开关决定的演示样例）",
    )
    fixture_group = parser.add_mutually_exclusive_group()
    fixture_group.add_argument(
        "--include-fixtures",
        action="store_true",
        help="显式同时导入 data/fixtures/sample_projects.json 演示样例",
    )
    fixture_group.add_argument(
        "--no-fixtures",
        action="store_true",
        help="显式跳过 data/fixtures/sample_projects.json 演示样例",
    )
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="仅校验 data/verified/*.json 的 ProjectRecord Schema 与证据覆盖率，不写数据库",
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=None,
        help="可选：指定 SQLite 数据库文件路径（默认读取 EXCHANGEPILOT_DB_PATH）",
    )
    parser.add_argument(
        "--verified-dir",
        type=Path,
        default=None,
        help="可选：指定已核验 JSON 目录（默认 data/verified/）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for `python -m backend.database.seed`."""
    args = _build_cli_parser().parse_args(argv)

    if args.validate_only:
        report = validate_verified_datasets(verified_dir=args.verified_dir)
        print(format_validation_report(report))
        return 0 if report.passed else 1

    include_fixtures: bool | None = None
    if args.include_fixtures:
        include_fixtures = True
    elif args.no_fixtures:
        include_fixtures = False

    summary = seed_database(
        db_path=args.db_path,
        include_fixtures=include_fixtures,
        reset=args.reset,
        verified_dir=args.verified_dir,
    )
    action = "已清空并重建导入" if args.reset else "已完成增量导入"
    print(
        f"{action} SQLite 项目库："
        f"verified={summary['verified_loaded']}，"
        f"fixtures={summary['fixtures_loaded']}，"
        f"total={summary['total_projects']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
