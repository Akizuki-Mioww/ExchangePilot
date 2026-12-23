"""Unit tests for backend.database.seed CLI (--reset, fixture flags, --validate-only)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from backend.config import FIXTURES_DIR, REPO_ROOT
from backend.database.db import count_projects, get_project_by_id, query_projects, upsert_project
from backend.database.seed import ensure_database_ready, main as seed_main, seed_database
from backend.schemas import ProjectRecord


def _sample_verified_dict(
    project_id: str = "VERIFIED-SYSU-2026F-01",
    university: str = "新加坡国立大学（核验库）",
) -> dict[str, Any]:
    raw = json.loads((FIXTURES_DIR / "sample_projects.json").read_text(encoding="utf-8"))
    item = dict(raw[0])
    item["project_id"] = project_id
    item["university"] = university
    item["verification_status"] = "已人工核验"
    item["is_demo_fixture"] = False
    item["is_session_only"] = False
    return item


def test_seed_cli_reset_rebuilds_db_and_respects_fixture_flags(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_path = tmp_path / "seed_reset_test.db"
    verified_dir = tmp_path / "verified"
    verified_dir.mkdir()

    # Pre-populate DB with isolated fixtures + a stale record that should vanish on --reset
    seed_database(db_path=db_path, include_fixtures=True, verified_dir=verified_dir)
    stale_rec = ProjectRecord.model_validate(_sample_verified_dict("STALE-OLD-01", "旧测试院校"))
    upsert_project(stale_rec, db_path=db_path)
    assert count_projects(db_path=db_path) == 4
    assert get_project_by_id("STALE-OLD-01", db_path=db_path) is not None

    # Write one verified JSON record
    verified_item = _sample_verified_dict("VERIFIED-SYSU-2026F-01", "东京大学（核验库）")
    (verified_dir / "batch_2026f.json").write_text(
        json.dumps([verified_item], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 1. --reset --no-fixtures wipes stale & demo records and imports only verified records
    rc = seed_main(
        [
            "--reset",
            "--no-fixtures",
            "--db-path",
            str(db_path),
            "--verified-dir",
            str(verified_dir),
        ]
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert "verified=1" in out
    assert "fixtures=0" in out
    assert count_projects(db_path=db_path) == 1
    assert get_project_by_id("STALE-OLD-01", db_path=db_path) is None
    assert get_project_by_id("DEMO-SYSU-2026F-01", db_path=db_path) is None
    assert get_project_by_id("VERIFIED-SYSU-2026F-01", db_path=db_path) is not None

    # 2. --reset --include-fixtures explicitly imports both verified records and sample fixtures
    rc2 = seed_main(
        [
            "--reset",
            "--include-fixtures",
            "--db-path",
            str(db_path),
            "--verified-dir",
            str(verified_dir),
        ]
    )
    out2 = capsys.readouterr().out
    assert rc2 == 0
    assert "verified=1" in out2
    assert "fixtures=3" in out2
    ids = {p.project_id for p in query_projects(db_path=db_path)}
    assert ids == {
        "VERIFIED-SYSU-2026F-01",
        "DEMO-SYSU-2026F-01",
        "DEMO-SYSU-2025F-02",
        "DEMO-SYSU-2026F-03",
    }

    # 3. Backward-compatible seed_database(db_path=..., include_fixtures=True) signature still works
    summary = seed_database(db_path=db_path, include_fixtures=True)
    assert summary["total_projects"] >= 3


def test_seed_cli_validate_only_passes_valid_verified_json_without_writing_db(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_path = tmp_path / "should_not_be_created.db"
    verified_dir = tmp_path / "verified"
    verified_dir.mkdir()

    valid_item = _sample_verified_dict("VERIFIED-VALID-01", "新加坡国立大学")
    (verified_dir / "valid.json").write_text(
        json.dumps([valid_item], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    rc = seed_main(
        [
            "--validate-only",
            "--db-path",
            str(db_path),
            "--verified-dir",
            str(verified_dir),
        ]
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert not db_path.exists()
    assert "[PASS]" in out
    assert "VERIFIED-VALID-01" in out
    assert "100.0%" in out


def test_seed_cli_validate_only_fails_on_schema_evidence_and_duplicate_errors(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_path = tmp_path / "never_created.db"
    verified_dir = tmp_path / "verified"
    verified_dir.mkdir()

    # Record 1: valid
    rec_ok = _sample_verified_dict("VERIFIED-DUP-01", "爱丁堡大学")
    # Record 2: duplicate project_id
    rec_dup = _sample_verified_dict("VERIFIED-DUP-01", "爱丁堡大学重复")
    # Record 3: missing evidence & missing_reasons for gpa_requirement -> evidence check fails
    rec_no_ev = _sample_verified_dict("VERIFIED-NO-EVID-02", "慕尼黑大学")
    rec_no_ev["evidence"] = dict(rec_no_ev["evidence"])
    rec_no_ev["evidence"].pop("gpa_requirement", None)
    rec_no_ev["missing_reasons"] = {}
    # Record 4: schema error (invalid project_type enum)
    rec_bad_schema = _sample_verified_dict("VERIFIED-BAD-SCHEMA-03", "苏黎世联邦理工学院")
    rec_bad_schema["project_type"] = "无效类型"

    (verified_dir / "mixed.json").write_text(
        json.dumps([rec_ok, rec_dup, rec_no_ev, rec_bad_schema], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    rc = seed_main(
        [
            "--validate-only",
            "--db-path",
            str(db_path),
            "--verified-dir",
            str(verified_dir),
        ]
    )
    out = capsys.readouterr().out
    assert rc == 1
    assert not db_path.exists()
    assert "重复的 project_id" in out
    assert "gpa_requirement" in out
    assert "ProjectRecord Schema 校验失败" in out
    assert "通过 1 / 失败 3" in out


def test_python_m_backend_database_seed_subprocess(tmp_path: Path) -> None:
    verified_dir = tmp_path / "verified"
    verified_dir.mkdir()
    valid_item = _sample_verified_dict("VERIFIED-SUBPROC-01", "牛津大学")
    (verified_dir / "subproc.json").write_text(
        json.dumps([valid_item], ensure_ascii=False),
        encoding="utf-8",
    )

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "backend.database.seed",
            "--validate-only",
            "--verified-dir",
            str(verified_dir),
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0
    assert "[PASS]" in proc.stdout
    assert "VERIFIED-SUBPROC-01" in proc.stdout
    assert "RuntimeWarning" not in proc.stderr

    # Lazy re-exports from backend.database remain intact for callers
    import backend.database as db_pkg

    assert db_pkg.ensure_database_ready is ensure_database_ready
    assert db_pkg.seed_database is seed_database


def test_seed_and_validate_only_skip_eval_manifest_json(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_path = tmp_path / "skip_manifest.db"
    verified_dir = tmp_path / "verified"
    verified_dir.mkdir()

    valid_item = _sample_verified_dict("VERIFIED-KEEP-01", "早稻田大学")
    (verified_dir / "SYSU-KEEP-01.json").write_text(
        json.dumps(valid_item, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    # Place an evaluation manifest JSON in the same directory; it must be ignored by both
    # --validate-only and seed_database().
    (verified_dir / "eval_manifest.json").write_text(
        json.dumps([{"case_id": "DEMO-01", "expect_valid_notice": False}], ensure_ascii=False),
        encoding="utf-8",
    )

    rc = seed_main(["--validate-only", "--verified-dir", str(verified_dir)])
    out = capsys.readouterr().out
    assert rc == 0
    assert "扫描 JSON 文件数：1" in out
    assert "VERIFIED-KEEP-01" in out

    summary = seed_database(
        db_path=db_path,
        include_fixtures=False,
        reset=True,
        verified_dir=verified_dir,
    )
    assert summary["verified_loaded"] == 1
    assert summary["total_projects"] == 1

