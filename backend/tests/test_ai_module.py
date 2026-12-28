"""Comprehensive offline unit tests for Module C (AI pipeline, parser, evidence, planner).

All tests run 100% offline with mocked DeepSeek responses and never require a real API key.
"""

from __future__ import annotations

import datetime as dt
import json
from datetime import date
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from backend.ai.client import AIUnavailableError, DeepSeekClient, VisionNotSupportedError
from backend.ai.document_parser import (
    EXCEL_MULTI_PROJECT_WARNING,
    LEGACY_XLS_WARNING,
    SCANNED_PDF_WARNING,
    VISION_NO_KEY_WARNING,
    VISION_REVIEW_WARNING,
    parse_document,
    parse_raw_text,
)
from backend.ai.evaluator import (
    build_demo_eval_cases,
    evaluate_extraction_cases,
    load_eval_manifest,
    render_comparison_markdown,
    render_extraction_markdown,
    run_baseline_comparison,
    run_live_smoke_check,
    score_extracted_project,
    write_manifest_template,
)
from backend.ai.evidence import normalize_for_matching, verify_evidence, verify_project_evidence
from backend.ai.extractor import (
    MAX_EXTRACTION_INPUT_CHARS,
    extract_notice,
    extract_notice_with_report,
)
from backend.ai.planner import generate_application_plan, generate_plan
from backend.config import FIXTURES_DIR, PROMPTS_DIR, get_settings
from backend.database.seed import load_default_profile, load_sample_notice_text
from backend.rules import evaluate_projects
from backend.schemas import (
    EligibilityStatus,
    ProjectRecord,
    RiskLevel,
    TimelineConflict,
    VerificationStatus,
)
from backend.timeline import analyze_timeline


# ---------------------------------------------------------------------------
# Helpers for building mock OpenAI/DeepSeek responses & synthetic documents
# ---------------------------------------------------------------------------


def _make_completion(
    content: str | None,
    *,
    finish_reason: str = "stop",
    reasoning_content: str | None = None,
) -> Any:
    msg = SimpleNamespace(content=content, reasoning_content=reasoning_content)
    choice = SimpleNamespace(message=msg, finish_reason=finish_reason)
    return SimpleNamespace(choices=[choice])


class _FakeOpenAIClient:
    """Deterministic fake OpenAI SDK client replaying queued responses or exceptions."""

    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if not self._responses:
            raise AssertionError("Unexpected extra call to chat.completions.create")
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _build_pdf_bytes_with_paragraph_and_table() -> bytes:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()

    # Paragraph 1 (ASCII + numbers for guaranteed built-in font rendering across OSes)
    page.insert_text(
        (50, 60),
        "2026 Fall University Exchange Program Notice: Undergraduate GPA >= 3.3/4.0, IELTS >= 6.5.",
        fontsize=11,
    )
    page.insert_text(
        (50, 95),
        "Application deadline is 2026-03-25. Late language submission is allowed until 2026-04-10.",
        fontsize=11,
    )

    # Draw a 2-row x 3-column bordered table so PyMuPDF find_tables() detects it reliably
    x_cols = [50, 220, 360, 520]
    y_rows = [140, 175, 210]
    for y in y_rows:
        page.draw_line((x_cols[0], y), (x_cols[-1], y))
    for x in x_cols:
        page.draw_line((x, y_rows[0]), (x, y_rows[-1]))

    cells = [
        ["University", "Min GPA", "Language Requirement"],
        ["NUS Singapore", "3.3/4.0", "IELTS 6.5 (Writing 6.0)"],
    ]
    for r_idx, row in enumerate(cells):
        for c_idx, val in enumerate(row):
            page.insert_text((x_cols[c_idx] + 6, y_rows[r_idx] + 22), val, fontsize=10)

    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def _build_scanned_like_pdf_bytes() -> bytes:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    # Very few characters (< 50 chars) simulating an image-only scanned PDF with page footer only
    page.insert_text((50, 50), "Page 1", fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def _build_docx_bytes_with_ordered_para_and_table() -> bytes:
    from docx import Document

    document = Document()
    document.add_paragraph("关于选拔 2026 年秋季学期赴海外合作高校交换生的通知")
    document.add_paragraph("一、申请条件：面向岭南学院大二、大三本科生，累计 GPA 不低于 3.3/4.0。")

    table = document.add_table(rows=2, cols=3)
    headers = ["合作院校", "语言要求", "网申截止"]
    values = ["新加坡国立大学", "雅思 6.5（写作 6.0）或托福 90", "2026-03-25"]
    for idx, text in enumerate(headers):
        table.cell(0, idx).text = text
    for idx, text in enumerate(values):
        table.cell(1, idx).text = text

    document.add_paragraph("二、补交政策：允许于 2026 年 4 月 10 日前补交合格语言成绩单。")

    buf = BytesIO()
    document.save(buf)
    return buf.getvalue()


def _load_fixture_projects() -> list[ProjectRecord]:
    raw = json.loads((FIXTURES_DIR / "sample_projects.json").read_text(encoding="utf-8"))
    return [ProjectRecord.model_validate(item) for item in raw]


# ---------------------------------------------------------------------------
# 1. Document Parser Tests (PDF / Word / Plain Text / Scanned / Error Guards)
# ---------------------------------------------------------------------------


def test_parse_raw_text_tags_paragraphs_cleanly() -> None:
    sample_text = load_sample_notice_text()
    parsed = parse_raw_text(sample_text, filename="sample_notice.txt")

    assert parsed.doc_type == "text"
    assert parsed.needs_manual_review is False
    assert parsed.is_scanned_or_empty is False
    assert parsed.char_count > 100
    assert len(parsed.blocks) >= 8
    assert parsed.blocks[0].location == "正文第1段"
    assert "[正文第1段]" in parsed.tagged_text
    assert "[正文第2段]" in parsed.tagged_text


def test_parse_pdf_extracts_paragraphs_and_tables_with_location_tags() -> None:
    pdf_bytes = _build_pdf_bytes_with_paragraph_and_table()
    parsed = parse_document(pdf_bytes, "nus_notice_2026f.pdf")

    assert parsed.doc_type == "pdf"
    assert parsed.page_count == 1
    assert parsed.needs_manual_review is False
    assert parsed.char_count >= 50
    assert "[第1页-正文第1段]" in parsed.tagged_text
    assert any(b.block_type == "table_row" for b in parsed.blocks)
    assert "[第1页-表1第1行]" in parsed.tagged_text
    assert "University | Min GPA | Language Requirement" in parsed.tagged_text
    assert "NUS Singapore | 3.3/4.0 | IELTS 6.5 (Writing 6.0)" in parsed.tagged_text


def test_parse_scanned_pdf_triggers_needs_manual_review() -> None:
    scanned_bytes = _build_scanned_like_pdf_bytes()
    parsed = parse_document(scanned_bytes, "scanned_notice.pdf")

    assert parsed.doc_type == "pdf"
    assert parsed.char_count < 50
    assert parsed.needs_manual_review is True
    assert parsed.is_scanned_or_empty is True
    assert any(SCANNED_PDF_WARNING in w for w in parsed.warnings)


def test_parse_multipage_sparse_pdf_triggers_avg_chars_guard() -> None:
    import pymupdf

    doc = pymupdf.open()
    for page_no in range(1, 5):
        page = doc.new_page()
        # 14 non-whitespace chars per page -> total 56 (>=50) but avg 14 (<20)
        page.insert_text((50, 50), f"HeaderPage000{page_no}", fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    parsed = parse_document(pdf_bytes, "multipage_scanned.pdf")
    assert parsed.page_count == 4
    assert parsed.char_count >= 50
    assert parsed.needs_manual_review is True
    assert any(SCANNED_PDF_WARNING in w for w in parsed.warnings)


def test_parse_docx_preserves_document_order_and_table_columns() -> None:
    docx_bytes = _build_docx_bytes_with_ordered_para_and_table()
    parsed = parse_document(docx_bytes, "lingnan_exchange_2026f.docx")

    assert parsed.doc_type == "docx"
    assert parsed.needs_manual_review is False
    assert parsed.char_count > 50

    locations = [b.location for b in parsed.blocks]
    assert locations == [
        "正文第1段",
        "正文第2段",
        "附件表1第1行",
        "附件表1第2行",
        "正文第3段",
    ]
    assert "[附件表1第1行] 合作院校 | 语言要求 | 网申截止" in parsed.tagged_text
    assert "[附件表1第2行] 新加坡国立大学 | 雅思 6.5（写作 6.0）或托福 90 | 2026-03-25" in parsed.tagged_text


def test_parse_document_handles_unsupported_corrupted_and_empty_safely() -> None:
    # Unsupported suffix
    res_ext = parse_document(b"fake archive content", "bundle.zip")
    assert res_ext.doc_type == "unsupported"
    assert res_ext.needs_manual_review is True
    assert len(res_ext.warnings) >= 1

    # Corrupted PDF
    res_bad_pdf = parse_document(b"not a real pdf binary header", "corrupted.pdf")
    assert res_bad_pdf.doc_type == "pdf"
    assert res_bad_pdf.needs_manual_review is True
    assert any("扫描件" in w or "损坏" in w for w in res_bad_pdf.warnings)

    # Corrupted DOCX
    res_bad_docx = parse_document(b"not a valid docx zip", "broken.docx")
    assert res_bad_docx.doc_type == "docx"
    assert res_bad_docx.needs_manual_review is True

    # Corrupted XLSX
    res_bad_xlsx = parse_document(b"not a valid xlsx zip", "broken.xlsx")
    assert res_bad_xlsx.doc_type == "xlsx"
    assert res_bad_xlsx.needs_manual_review is True

    # Empty bytes
    res_empty = parse_document(b"", "empty.pdf")
    assert res_empty.needs_manual_review is True
    assert res_empty.char_count == 0


# ---------------------------------------------------------------------------
# 2. Deterministic Evidence Anti-Hallucination Tests (evidence.py)
# ---------------------------------------------------------------------------


def test_verify_evidence_marks_real_quotes_verified_and_intercepts_fabricated_quotes() -> None:
    notice_text = load_sample_notice_text()
    parsed_doc = parse_raw_text(notice_text, filename="sample_notice.txt")

    extracted = {
        "project_id": "SESSION-TEST-HKU",
        "university": "香港大学",
        "country_region": "中国香港",
        "project_type": "校级",
        "academic_term": "2027秋",
        "eligible_students": {
            "all_colleges": True,
            "colleges": [],
            "majors": [],
            "grades": ["2025级", "2026级"],
            "raw_text": "选派年级：2025级，2026级；选派专业：不限。",
        },
        "gpa_requirement": {
            "min_gpa": 3.0,
            "scale": None,
            "scale_label": None,
            "raw_text": "平均绩点3.0或以上",
        },
        "language_requirements": [
            {
                "test_type": "IELTS",
                "min_total": 7.0,  # Fabricated!
                "min_subscores": {"writing": 6.5},
                "raw_text": "雅思总分不低于 7.0",
            }
        ],
        "application_deadline": "2027-01-25",
        "allow_late_language": "未知",
        "evidence": {
            # Verbatim quote with minor full-width/half-width & spacing differences -> VERIFIED
            "eligible_students": [
                {
                    "quote": "选派年级: 2025级, 2026级; 选派专业: 不限.",
                    "location": "正文第11段",
                    "is_missing": False,
                }
            ],
            "gpa_requirement": [
                {
                    "quote": "学习成绩优良，重考或重修后无不及格成绩，具有较强的学习能力、实践能力和创新能力，平均绩点3.0或以上。",
                    "location": "正文第13段",
                    "is_missing": False,
                }
            ],
            # Fabricated hallucination quote -> MUST be UNVERIFIED and downgraded!
            "language_requirements.ielts": [
                {
                    "quote": "外方强制要求雅思总分不低于 7.0，且写作必须达到 6.5 以上方可申请。",
                    "location": "正文第15段",
                    "is_missing": False,
                }
            ],
            "application_deadline": [
                {
                    "quote": "2027年1月25日前，符合条件的学生填写申请表（附件1）、成绩单（中英文版本）、英语水平证明、课程计划、个人陈述",
                    "location": "正文第19段",
                    "is_missing": False,
                }
            ],
            "allow_late_language": [
                {
                    "quote": None,
                    "location": "正文第三部分第（一）条未见补交条款",
                    "is_missing": True,
                    "missing_reason": "原文未提及是否允许截止后补交语言成绩",
                }
            ],
        },
    }

    report = verify_evidence(extracted, parsed_doc)

    assert report.field_statuses["eligible_students"] == "VERIFIED"
    assert report.field_statuses["gpa_requirement"] == "VERIFIED"
    assert report.field_statuses["application_deadline"] == "VERIFIED"
    assert report.field_statuses["allow_late_language"] == "MISSING_ANNOTATED"
    assert report.field_statuses["language_requirements.ielts"] == "UNVERIFIED"

    # Mandatory downgrade rule: unverified hard field added to uncertain_fields & needs_manual_review=True
    assert report.needs_manual_review is True
    uncertain_paths = {item.field_path for item in report.uncertain_fields}
    assert "language_requirements" in uncertain_paths
    lang_alert = next(it for it in report.uncertain_fields if it.field_path == "language_requirements")
    assert lang_alert.severity == RiskLevel.HIGH


def test_verify_evidence_fuzzy_partial_match_and_numeric_tampering_guard() -> None:
    parsed_doc = parse_raw_text(
        "一、学业要求：申请者累计平均学分绩点（GPA）须不低于 3.3/4.0，且无挂科记录。\n"
        "二、报名截止日期为 2026 年 3 月 25 日 17:00，逾期不予受理。",
        filename="fuzzy_test.txt",
    )

    extracted = {
        "gpa_requirement": {"min_gpa": 3.3, "scale": 4.0},
        "application_deadline": "2026-03-28",  # Tampered date!
        "evidence": {
            # Slight wording drop ("须" omitted) with same numbers -> PARTIAL_MATCH (>= 0.85)
            "gpa_requirement": [
                {
                    "quote": "申请者累计平均学分绩点（GPA）不低于 3.3/4.0，且无挂科记录。",
                    "location": "正文第1段",
                    "is_missing": False,
                }
            ],
            # High text similarity, but tampered day 25 -> 28 -> MUST be UNVERIFIED!
            "application_deadline": [
                {
                    "quote": "报名截止日期为 2026 年 3 月 28 日 17:00，逾期不予受理。",
                    "location": "正文第2段",
                    "is_missing": False,
                }
            ],
        },
    }

    report = verify_evidence(extracted, parsed_doc)
    assert report.field_statuses["gpa_requirement"] == "PARTIAL_MATCH"
    assert report.field_statuses["application_deadline"] == "UNVERIFIED"
    assert report.needs_manual_review is True

    # Both hard fields lack VERIFIED evidence, so both must be downgraded
    uncertain_paths = {it.field_path for it in report.uncertain_fields}
    assert "gpa_requirement" in uncertain_paths
    assert "application_deadline" in uncertain_paths


def test_verify_evidence_downgrades_hard_fields_missing_any_evidence() -> None:
    parsed_doc = parse_raw_text("关于选拔 2026 秋交换生的通知，欢迎全校同学关注。", filename="brief.txt")
    extracted = {
        "gpa_requirement": {"min_gpa": 3.5, "scale": 4.0},
        "application_deadline": "2026-03-30",
        "allow_late_language": "是",
        "evidence": {},  # No supporting quotes at all!
    }
    report = verify_evidence(extracted, parsed_doc)
    assert report.needs_manual_review is True
    uncertain_paths = {it.field_path for it in report.uncertain_fields}
    assert {"gpa_requirement", "application_deadline", "allow_late_language"}.issubset(uncertain_paths)


def test_verify_evidence_normalization_handles_fullwidth_and_punctuation() -> None:
    a = normalize_for_matching("GPA（4.0分制）不低于　3.3 / 4.0，写作不低于 6.0。")
    b = normalize_for_matching("gpa(4.0分制)不低于3.3/4.0, 写作不低于6.0.")
    assert a == b


def test_verify_project_evidence_with_source_text_rejects_fabricated_quote() -> None:
    projects = _load_fixture_projects()
    nus = projects[0].model_copy(deep=True)
    # Source text does NOT contain the fixture quotes
    report = verify_project_evidence(nus, source_text="这是一段完全不相关的文本。")
    assert report.passed is False
    assert report.unverified_count >= 1


# ---------------------------------------------------------------------------
# 3. DeepSeek Client & Extractor Exception / Retry / Irrelevant Notice Tests
# ---------------------------------------------------------------------------


def test_deepseek_client_key_priority_and_no_key_raises_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    monkeypatch.setenv("LLM_API_KEY", "")
    client_no_key = DeepSeekClient()
    assert client_no_key.is_available() is False
    with pytest.raises(AIUnavailableError):
        client_no_key.chat_json("Return JSON", "hello")

    # LLM_API_KEY acts as fallback when DEEPSEEK_API_KEY is unset
    monkeypatch.setenv("LLM_API_KEY", "sk-llm-fallback-11111")
    client_llm_fallback = DeepSeekClient()
    assert client_llm_fallback.is_available() is True
    assert client_llm_fallback._api_key == "sk-llm-fallback-11111"
    assert "sk-llm-fallback-11111" not in repr(client_llm_fallback)

    # DEEPSEEK_API_KEY overrides LLM_API_KEY
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-env-secret-12345")
    client_env = DeepSeekClient()
    assert client_env.is_available() is True
    assert client_env._api_key == "sk-env-secret-12345"
    assert "sk-env-secret-12345" not in repr(client_env)

    # Runtime key overrides both env keys
    client_runtime = DeepSeekClient(api_key="sk-runtime-secret-99999")
    assert client_runtime.is_available() is True
    assert client_runtime._api_key == "sk-runtime-secret-99999"
    assert "sk-runtime-secret-99999" not in repr(client_runtime)


def test_deepseek_client_retries_on_empty_content_and_ignores_reasoning_content() -> None:
    fake_sdk = _FakeOpenAIClient(
        [
            # Attempt 1: DeepSeek JSON-mode empty content edge case (with reasoning_content present)
            _make_completion("", finish_reason="stop", reasoning_content="thinking..."),
            # Attempt 2: Valid JSON object (reasoning_content must be ignored)
            _make_completion(
                '{"is_valid_exchange_notice": true, "status": "ok"}',
                finish_reason="stop",
                reasoning_content='{"not_this": true}',
            ),
        ]
    )
    client = DeepSeekClient(api_key="sk-test-key", model="deepseek-flash", openai_client=fake_sdk)

    res = client.chat_json(
        system_prompt="请输出 JSON 对象",
        user_prompt="测试",
        max_tokens=4096,
        temperature=0.0,
        max_retries=2,
    )

    assert res.ok is True
    assert res.data == {"is_valid_exchange_notice": True, "status": "ok"}
    assert res.attempts == 2
    assert len(res.failure_reasons) == 1
    assert "空内容" in res.failure_reasons[0]
    assert fake_sdk.calls[0]["response_format"] == {"type": "json_object"}
    assert fake_sdk.calls[0]["temperature"] == 0.0
    assert fake_sdk.calls[0]["max_tokens"] == 4096


def test_deepseek_client_retries_length_and_invalid_json_then_returns_structured_error() -> None:
    fake_sdk = _FakeOpenAIClient(
        [
            _make_completion('{"partial": ', finish_reason="length"),
            _make_completion("not-valid-json", finish_reason="stop"),
            _make_completion("   ", finish_reason="stop"),
        ]
    )
    client = DeepSeekClient(api_key="sk-test-key", openai_client=fake_sdk)

    res = client.chat_json("Output JSON", "test", max_retries=2)

    assert res.ok is False
    assert res.data is None
    assert res.attempts == 3
    assert res.error_code == "EMPTY_CONTENT"
    assert len(res.failure_reasons) == 3
    assert "截断" in res.failure_reasons[0]
    assert "无法解析" in res.failure_reasons[1]
    assert "空内容" in res.failure_reasons[2]


def test_extractor_no_key_degradation_and_cached_sample(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    monkeypatch.setenv("LLM_API_KEY", "")
    notice_text = load_sample_notice_text()

    no_key_res = extract_notice(raw_text=notice_text)
    assert no_key_res.mode == "UNAVAILABLE_NO_KEY"
    assert no_key_res.is_live_ai is False
    assert no_key_res.draft_project is None
    assert "预存样例" in no_key_res.message

    cached_res = extract_notice(use_cached_sample=True)
    assert cached_res.mode == "CACHED_SAMPLE"
    assert cached_res.is_cached_sample is True
    assert cached_res.is_live_ai is False
    assert cached_res.draft_project is not None
    assert "预存样例" in cached_res.source_label


def test_extractor_rejects_irrelevant_document_via_deepseek() -> None:
    fake_sdk = _FakeOpenAIClient(
        [
            _make_completion(
                json.dumps(
                    {
                        "is_valid_exchange_notice": False,
                        "rejection_reason": "该文档为普通学期课程表，不包含国际交换选拔条件或合作院校信息。",
                        "draft_project": None,
                        "missing_fields": {},
                        "uncertain_fields": [],
                    },
                    ensure_ascii=False,
                )
            )
        ]
    )
    client = DeepSeekClient(api_key="sk-test-key", openai_client=fake_sdk)

    irrelevant_text = (
        "2026年春季学期本科生个人课程表\n"
        "周一 08:00-09:40 高等数学（南校园逸夫楼201）\n"
        "周二 10:00-11:40 大学英语（南校园教学楼305）\n"
        "周三 14:20-16:00 宏观经济学（岭南堂102）"
    )
    pipeline_res = extract_notice_with_report(raw_text=irrelevant_text, client=client)

    assert pipeline_res.is_valid_exchange_notice is False
    assert pipeline_res.rejection_reason is not None and "课程表" in pipeline_res.rejection_reason
    assert pipeline_res.response.mode == "DOCUMENT_ERROR"
    assert pipeline_res.response.draft_project is None


def test_extractor_end_to_end_live_mock_runs_pydantic_and_evidence_check() -> None:
    notice_text = load_sample_notice_text()
    mock_payload = {
        "is_valid_exchange_notice": True,
        "rejection_reason": None,
        "draft_project": {
            "project_id": "SESSION-UPLOAD-HKU-2027F",
            "university": "香港大学",
            "project_name": "香港大学 2027 秋季校级交换项目",
            "country_region": "中国香港",
            "project_type": "校级",
            "academic_term": "2027秋",
            "eligible_students": {
                "all_colleges": True,
                "colleges": [],
                "majors": [],
                "grades": ["2025级", "2026级"],
                "raw_text": "选派年级：2025级，2026级；选派专业：不限。",
            },
            "gpa_requirement": {
                "min_gpa": 3.0,
                "scale": None,
                "scale_label": None,
                "raw_text": "平均绩点3.0或以上",
            },
            "language_requirements": [
                {
                    "test_type": "IELTS",
                    "min_total": 6.5,
                    "min_subscores": {},
                    "raw_text": "IELTS-6.5分及以上（距离2027年9月仍在2年有效期内）",
                },
                {
                    "test_type": "TOEFL",
                    "min_total": 95.0,
                    "min_subscores": {"writing": 25.0, "speaking": 25.0},
                    "raw_text": "TOEFL成绩须达到95分及以上（写作和口语单项均不低于25）",
                },
            ],
            "application_deadline": "2027-01-25",
            "language_deadline": None,
            "required_documents": ["申请表（附件1）", "成绩单（中英文版本）", "英语水平证明"],
            "source_url": None,
            "application_status": "开放",
            "allow_late_language": "未知",
            "exchange_period": {"start_ym": "2027-09", "end_ym": "2027-12", "raw_text": "2027年9月-2027年12月"},
            "is_historical_batch": "否",
            "conflict_note": "意向申请法学院或经济学院须另核附件2具体要求",
            "evidence": {
                "eligible_students": [
                    {
                        "quote": "选派年级：2025级，2026级；选派专业：不限。",
                        "location": "正文第11段",
                        "is_missing": False,
                    }
                ],
                "gpa_requirement": [
                    {
                        # Hallucinated quote to verify extractor downgrades it automatically!
                        "quote": "要求申请者平均绩点必须达到 3.8 以上并排名前 5%。",
                        "location": "正文第13段",
                        "is_missing": False,
                    }
                ],
                "language_requirements.ielts": [
                    {
                        "quote": "TOEFL成绩须达到95分及以上（2026年1月21日及之后参加的考试：总分5.0及以上，写作和口语单项均不低于5.0；2026年1月21日之前参加的考试：总分95及以上，写作和口语单项均不低于25，均须在同一次考试中取得）或IELTS-6.5分及以上（距离2027年9月仍在2年有效期内）。",
                        "location": "正文第15段",
                        "is_missing": False,
                        "conflict_flag": True,
                    },
                    {
                        "quote": "（如有意向交换至香港大学法学院或经济学院，具体要求见附件2）",
                        "location": "正文第15段",
                        "is_missing": False,
                        "conflict_flag": True,
                    },
                ],
                "application_deadline": [
                    {
                        "quote": "2027年1月25日前，符合条件的学生填写申请表（附件1）、成绩单（中英文版本）、英语水平证明、课程计划、个人陈述",
                        "location": "正文第19段",
                        "is_missing": False,
                    }
                ],
                "allow_late_language": [
                    {
                        "quote": None,
                        "location": "正文第19段未见补交说明",
                        "is_missing": True,
                        "missing_reason": "原文未提及",
                    }
                ],
            },
            "missing_reasons": {},
            "verification_status": "AI待复核",
            "verified_at": None,
        },
        "missing_fields": {"language_deadline": "原文未提及"},
        "uncertain_fields": [],
    }
    fake_sdk = _FakeOpenAIClient([_make_completion(json.dumps(mock_payload, ensure_ascii=False))])
    client = DeepSeekClient(api_key="sk-test-key", openai_client=fake_sdk)

    result = extract_notice_with_report(
        raw_text=notice_text,
        source_url="https://jwxt.sysu.edu.cn/test-hku",
        notice_version="2027秋 v2.0",
        client=client,
    )

    resp = result.response
    assert resp.mode == "LIVE_AI"
    assert resp.is_live_ai is True
    assert resp.draft_project is not None
    assert resp.draft_project.is_session_only is True
    assert resp.draft_project.verification_status == VerificationStatus.AI_PENDING_REVIEW
    assert resp.draft_project.missing_reasons["language_deadline"] == "原文未提及"

    # Deterministic evidence back-check must catch hallucinated GPA quote & preserved conflict
    assert result.evidence_report is not None
    assert result.evidence_report.needs_manual_review is True
    uncertain_paths = {u.field_path for u in resp.uncertain_fields}
    assert "gpa_requirement" in uncertain_paths
    assert "language_requirements.ielts" in uncertain_paths


# ---------------------------------------------------------------------------
# 4. Planner Offline Degradation & Anti-Overreach Tests (planner.py)
# ---------------------------------------------------------------------------


def test_planner_offline_template_preserves_four_states_and_three_columns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    monkeypatch.setenv("LLM_API_KEY", "")
    profile = load_default_profile()
    projects = _load_fixture_projects()
    eval_resp = evaluate_projects(profile, projects)
    timeline_resp = analyze_timeline(profile, projects)

    before_statuses = {r.project_id: r.overall_status for r in eval_resp.results}
    assert before_statuses == {
        "DEMO-SYSU-2026F-01": EligibilityStatus.NOT_ELIGIBLE,
        "DEMO-SYSU-2025F-02": EligibilityStatus.NEEDS_VERIFICATION,
        "DEMO-SYSU-2026F-03": EligibilityStatus.NOT_APPLICABLE,
    }

    plan_out = generate_plan(
        profile=profile,
        eligibility_result=eval_resp,
        timeline_result=timeline_resp,
        projects=projects,
    )

    assert plan_out.mode == "offline_template"
    assert len(plan_out.source_facts) >= 3
    assert len(plan_out.ai_inferences) >= 1
    assert len(plan_out.items_to_verify) >= 1

    # D-module four-state statuses must be 100% untouched
    assert plan_out.preserved_statuses == before_statuses
    assert {r.project_id: r.overall_status for r in eval_resp.results} == before_statuses

    # API adapter maps offline_template cleanly to GeneratePlanResponse contract
    api_resp = generate_application_plan(profile=profile, projects=projects)
    assert api_resp.mode == "RULE_BASED_NO_KEY"
    assert "offline_template" in api_resp.mode_label
    assert len(api_resp.source_facts) >= 3
    assert len(api_resp.ai_inferences) >= 1
    assert len(api_resp.items_to_verify) >= 1


def test_planner_live_ai_sanitizes_admission_promises_and_never_overrides_rules() -> None:
    profile = load_default_profile()
    projects = _load_fixture_projects()
    eval_resp = evaluate_projects(profile, projects)
    timeline_resp = analyze_timeline(profile, projects)
    before_statuses = {r.project_id: r.overall_status for r in eval_resp.results}

    # Simulated overreaching LLM output attempting to promise admission & fabricate source_facts
    overreaching_llm_json = {
        "overview": "只要提高写作到6.0，新加坡国立大学保证录取、一定通过！",
        "source_facts": [
            {
                "item_id": "fake-fact",
                "title": "苏黎世联邦理工学院：满足已知条件",  # False override attempt!
                "detail": "你完全符合条件",
                "project_id": "DEMO-SYSU-2026F-03",
                "priority": "HIGH",
                "source_tag": "原文事实",
                "evidence_refs": [],
            }
        ],
        "ai_inferences": [
            {
                "item_id": "ai-1",
                "title": "冲刺雅思写作，稳录新加坡国立大学",
                "detail": "考到 6.5 必过，保证录取，同时优先准备个人学习计划。",
                "project_id": "DEMO-SYSU-2026F-01",
                "suggested_due_date": "2026-04-10",
                "priority": "HIGH",
                "source_tag": "AI 推断",
                "evidence_refs": ["language_requirements"],
            }
        ],
        "items_to_verify": [
            {
                "item_id": "ai-v-1",
                "title": "确认院系推荐表盖章流程",
                "detail": "建议提前向岭南学院教务老师确认院系推荐意见表签章所需工作日。",
                "project_id": "DEMO-SYSU-2026F-01",
                "priority": "MEDIUM",
                "source_tag": "待核实项",
                "evidence_refs": ["required_documents"],
            }
        ],
    }

    fake_sdk = _FakeOpenAIClient([_make_completion(json.dumps(overreaching_llm_json, ensure_ascii=False))])
    client = DeepSeekClient(api_key="sk-test-key", openai_client=fake_sdk)

    plan_out = generate_plan(
        profile=profile,
        eligibility_result=eval_resp,
        timeline_result=timeline_resp,
        projects=projects,
        client=client,
    )

    assert plan_out.mode == "live_ai"
    # Rule engine verdicts remain 100% intact
    assert plan_out.preserved_statuses == before_statuses
    eth_fact = next(f for f in plan_out.source_facts if f.project_id == "DEMO-SYSU-2026F-03")
    assert "不适用" in eth_fact.title
    assert "满足已知条件" not in eth_fact.title

    # Forbidden admission guarantee phrases must be sanitized
    combined_text = plan_out.overview + " " + " ".join(i.title + " " + i.detail for i in plan_out.ai_inferences)
    for forbidden in ("保证录取", "一定通过", "稳录", "必过"):
        assert forbidden not in combined_text


# ---------------------------------------------------------------------------
# 5. Prompt Files Contract Checks
# ---------------------------------------------------------------------------


def test_prompts_satisfy_deepseek_json_and_schema_requirements() -> None:
    extraction_prompt = (PROMPTS_DIR / "extraction.txt").read_text(encoding="utf-8")
    planning_prompt = (PROMPTS_DIR / "planning.txt").read_text(encoding="utf-8")

    assert "JSON" in extraction_prompt
    for token in (
        "is_valid_exchange_notice",
        "rejection_reason",
        "draft_project",
        "eligible_students",
        "gpa_requirement",
        "language_requirements",
        "application_deadline",
        "allow_late_language",
        "is_historical_batch",
        "conflict_note",
        "evidence",
        "missing_fields",
        "原文未提及",
    ):
        assert token in extraction_prompt

    assert "JSON" in planning_prompt
    for token in ("source_facts", "ai_inferences", "items_to_verify", "保证录取", "一定通过"):
        assert token in planning_prompt


# ---------------------------------------------------------------------------
# 6. Excel (.xlsx / .xls), Cloud Vision (Image / Scanned PDF) & Blank Form Tests
# ---------------------------------------------------------------------------


def _build_xlsx_with_merged_cells_and_two_row_header() -> bytes:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "2026秋项目汇总"

    # Two-row multi-level header:
    # A1:A2 国家/地区 | B1:B2 交换院校 | C1:D1 语言要求 (C2=雅思, D2=托福) | E1:E2 GPA要求 | F1:F2 报名截止
    ws["A1"] = "国家/地区"
    ws["B1"] = "交换院校"
    ws["C1"] = "语言要求"
    ws["C2"] = "雅思"
    ws["D2"] = "托福"
    ws["E1"] = "GPA要求"
    ws["F1"] = "报名截止"

    ws.merge_cells("A1:A2")
    ws.merge_cells("B1:B2")
    ws.merge_cells("C1:D1")
    ws.merge_cells("E1:E2")
    ws.merge_cells("F1:F2")

    # Vertically merged region cell across rows 3 & 4 ("英国" shared by two universities)
    ws["A3"] = "英国"
    ws.merge_cells("A3:A4")
    ws["B3"] = "爱丁堡大学"
    ws["C3"] = "6.5(单项5.5)"
    ws["D3"] = "92(单项20)"
    ws["E3"] = 3.2
    ws["F3"] = dt.date(2026, 3, 20)

    ws["B4"] = "曼彻斯特大学"
    ws["C4"] = "6.5(写作6.0)"
    ws["D4"] = "90"
    ws["E4"] = 3.0
    ws["F4"] = dt.date(2026, 3, 25)

    buf = BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def _build_large_xlsx_summary(row_count: int = 25) -> bytes:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "校级一览表"
    ws.append(["国家/地区", "交换院校", "GPA要求", "语言要求", "报名截止"])
    for idx in range(1, row_count + 1):
        ws.append(["欧洲", f"合作大学{idx}", "3.2/4.0", "雅思 6.5", "2026-03-20"])
    buf = BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def _build_multipage_scanned_pdf(page_count: int = 7) -> bytes:
    import pymupdf

    doc = pymupdf.open()
    for page_no in range(1, page_count + 1):
        page = doc.new_page()
        page.insert_text((40, 40), f"P{page_no}", fontsize=9)
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def _build_blank_self_eval_docx() -> bytes:
    from docx import Document

    doc = Document()
    doc.add_paragraph("中山大学本科生国际交换项目拟推荐自评表")
    table = doc.add_table(rows=5, cols=4)
    rows = [
        ["姓名", "", "学号", ""],
        ["所属学院", "", "专业/年级", ""],
        ["平均学分绩点(GPA)", "", "专业排名", ""],
        ["外语考试类型与成绩", "", "联系电话", ""],
        ["院系审核意见（盖章）", "", "签字日期", ""],
    ]
    for r_idx, row in enumerate(rows):
        for c_idx, val in enumerate(row):
            table.cell(r_idx, c_idx).text = val
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_parse_xlsx_merged_cells_and_two_row_header() -> None:
    xlsx_bytes = _build_xlsx_with_merged_cells_and_two_row_header()
    parsed = parse_document(xlsx_bytes, "2026f_exchange_list.xlsx")

    assert parsed.doc_type == "xlsx"
    assert parsed.needs_manual_review is False
    assert parsed.is_scanned_or_empty is False
    assert len(parsed.blocks) == 2

    row3 = parsed.blocks[0]
    row4 = parsed.blocks[1]
    assert row3.location == "附件表: 2026秋项目汇总 第3行"
    assert row4.location == "附件表: 2026秋项目汇总 第4行"

    assert "[附件表: 2026秋项目汇总 第3行]" in parsed.tagged_text
    assert "国家/地区: 英国" in row3.text
    assert "交换院校: 爱丁堡大学" in row3.text
    assert "语言要求-雅思: 6.5(单项5.5)" in row3.text
    assert "语言要求-托福: 92(单项20)" in row3.text
    assert "GPA要求: 3.2" in row3.text
    assert "报名截止: 2026-03-20" in row3.text

    # Vertically merged "英国" must be backfilled on row 4!
    assert "国家/地区: 英国" in row4.text
    assert "交换院校: 曼彻斯特大学" in row4.text
    assert "语言要求-雅思: 6.5(写作6.0)" in row4.text
    assert "语言要求-托福: 90" in row4.text
    assert "报名截止: 2026-03-25" in row4.text


def test_parse_xlsx_large_summary_emits_multi_project_warning() -> None:
    large_xlsx = _build_large_xlsx_summary(row_count=25)
    parsed = parse_document(large_xlsx, "all_25_projects.xlsx")

    assert parsed.doc_type == "xlsx"
    assert len(parsed.blocks) == 25
    assert any(EXCEL_MULTI_PROJECT_WARNING in w for w in parsed.warnings)


def test_parse_legacy_xls_returns_friendly_manual_review_warning() -> None:
    parsed = parse_document(b"\xd0\xcf\x11\xe0legacy xls payload", "2026秋项目表.xls")

    assert parsed.doc_type == "xls"
    assert parsed.needs_manual_review is True
    assert parsed.is_scanned_or_empty is True
    assert any(LEGACY_XLS_WARNING in w for w in parsed.warnings)
    assert any(".xlsx" in w for w in parsed.warnings)


def test_transcribe_image_passes_high_detail_and_handles_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("VISION_API_KEY", "")

    # 1. No API key raises AIUnavailableError
    no_key_client = DeepSeekClient()
    assert no_key_client.is_vision_available() is False
    with pytest.raises(AIUnavailableError):
        no_key_client.transcribe_image(b"\x89PNG\r\n\x1a\nfake", mime_type="image/png")

    # 2. Successful vision call uses base64 data URI + detail="high"
    fake_sdk = _FakeOpenAIClient([_make_completion("GPA 不低于 3.3/4.0 | 雅思 6.5")])
    client = DeepSeekClient(
        api_key="sk-vision-test",
        vision_model="deepseek-flash",
        openai_client=fake_sdk,
    )
    text = client.transcribe_image(b"\x89PNG\r\n\x1a\nfake", mime_type="image/png", page_hint="第1页")
    assert text == "GPA 不低于 3.3/4.0 | 雅思 6.5"
    assert len(fake_sdk.calls) == 1
    user_msg = fake_sdk.calls[0]["messages"][1]["content"]
    img_part = next(part for part in user_msg if part["type"] == "image_url")
    assert img_part["image_url"]["detail"] == "high"
    assert img_part["image_url"]["url"].startswith("data:image/png;base64,")
    assert "[模糊待核对]" in fake_sdk.calls[0]["messages"][0]["content"]

    # 3. Unsupported image_url error maps cleanly to VisionNotSupportedError
    class _UnsupportedImgErr(Exception):
        status_code = 400

    failing_sdk = _FakeOpenAIClient([_UnsupportedImgErr("unknown variant `image_url`, expected `text`")])
    unsupported_client = DeepSeekClient(api_key="sk-vision-test", openai_client=failing_sdk)
    with pytest.raises(VisionNotSupportedError):
        unsupported_client.transcribe_image(b"\x89PNG\r\n\x1a\nfake", mime_type="image/png")


def test_parse_image_and_scanned_pdf_with_vision_and_no_key_degradation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("VISION_API_KEY", "")

    # 1. Image without API key degrades gracefully without raising
    no_key_client = DeepSeekClient()
    img_no_key = parse_document(b"\x89PNG\r\n\x1a\nfakeimage", "notice.png", ai_client=no_key_client)
    assert img_no_key.doc_type == "image"
    assert img_no_key.tagged_text == ""
    assert img_no_key.needs_manual_review is True
    assert img_no_key.vision_unavailable_no_key is True
    assert any(VISION_NO_KEY_WARNING in w for w in img_no_key.warnings)

    # 2. Image with mocked vision client tags output & forces needs_manual_review=True
    fake_img_sdk = _FakeOpenAIClient(
        [
            _make_completion(
                "关于选拔2026年秋季学期赴爱丁堡大学交换生的通知\n"
                "累计GPA不低于3.2/4.0，雅思总分6.5（单项5.5），报名截止2026年3月20日。"
            )
        ]
    )
    img_client = DeepSeekClient(api_key="sk-test", openai_client=fake_img_sdk)
    img_parsed = parse_document(b"\x89PNG\r\n\x1a\nfakeimage", "edinburgh_notice.png", ai_client=img_client)
    assert img_parsed.doc_type == "image"
    assert img_parsed.used_vision is True
    assert img_parsed.needs_manual_review is True
    assert img_parsed.is_scanned_or_empty is False
    assert "[图片-视觉识别原文]" in img_parsed.tagged_text
    assert any(VISION_REVIEW_WARNING in w for w in img_parsed.warnings)
    img_content = fake_img_sdk.calls[0]["messages"][1]["content"]
    assert img_content[1]["image_url"]["detail"] == "high"

    # 3. 7-page scanned PDF is truncated to VISION_MAX_PDF_PAGES=5, passes detail="high", forces review
    seven_page_pdf = _build_multipage_scanned_pdf(page_count=7)
    fake_pdf_sdk = _FakeOpenAIClient(
        [
            _make_completion(f"第{p}页交换项目通知：面向全校大二大三本科生，GPA不低于3.3，雅思6.5，截止2026-03-25。")
            for p in range(1, 6)
        ]
    )
    pdf_client = DeepSeekClient(api_key="sk-test", vision_max_pdf_pages=5, openai_client=fake_pdf_sdk)
    pdf_parsed = parse_document(seven_page_pdf, "scanned_7pages.pdf", ai_client=pdf_client)

    assert pdf_parsed.doc_type == "pdf"
    assert pdf_parsed.page_count == 7
    assert pdf_parsed.used_vision is True
    assert pdf_parsed.needs_manual_review is True
    assert pdf_parsed.is_scanned_or_empty is False
    assert len(fake_pdf_sdk.calls) == 5
    assert all(
        call["messages"][1]["content"][1]["image_url"]["detail"] == "high"
        for call in fake_pdf_sdk.calls
    )
    assert [b.location for b in pdf_parsed.blocks] == [
        f"扫描PDF第{p}页-视觉识别原文" for p in range(1, 6)
    ]
    assert any("仅自动识别前 5 页" in w for w in pdf_parsed.warnings)
    assert any(VISION_REVIEW_WARNING in w for w in pdf_parsed.warnings)

    # 4. Scanned PDF without API key degrades gracefully without raising
    pdf_no_key = parse_document(seven_page_pdf, "scanned_7pages.pdf", ai_client=no_key_client)
    assert pdf_no_key.needs_manual_review is True
    assert pdf_no_key.is_scanned_or_empty is True
    assert any(SCANNED_PDF_WARNING in w for w in pdf_no_key.warnings)


def test_extractor_image_flow_forwards_manual_review_warnings_and_verifies_evidence() -> None:
    transcribed_text = (
        "关于选拔2026年秋季学期赴爱丁堡大学校级交换生的通知\n"
        "面向全校全日制大二、大三本科生，累计GPA不低于3.2/4.0，雅思总分6.5且写作不低于5.5，网申截止2026年3月20日，不接受补交语言成绩。"
    )
    extraction_json = {
        "is_valid_exchange_notice": True,
        "rejection_reason": None,
        "draft_project": {
            "project_id": "SESSION-IMG-EDIN",
            "university": "爱丁堡大学",
            "country_region": "英国",
            "project_type": "校级",
            "academic_term": "2026秋",
            "eligible_students": {
                "all_colleges": True,
                "colleges": [],
                "majors": [],
                "grades": ["大二", "大三"],
                "raw_text": "全校全日制大二、大三本科生",
            },
            "gpa_requirement": {"min_gpa": 3.2, "scale": 4.0, "scale_label": "4.0分制", "raw_text": "累计GPA不低于3.2/4.0"},
            "language_requirements": [
                {"test_type": "IELTS", "min_total": 6.5, "min_subscores": {"writing": 5.5}, "raw_text": "雅思总分6.5且写作不低于5.5"}
            ],
            "application_deadline": "2026-03-20",
            "allow_late_language": "否",
            "application_status": "开放",
            "is_historical_batch": "否",
            "evidence": {
                "eligible_students": [{"quote": "面向全校全日制大二、大三本科生", "location": "图片-视觉识别原文", "is_missing": False}],
                "gpa_requirement": [{"quote": "累计GPA不低于3.2/4.0", "location": "图片-视觉识别原文", "is_missing": False}],
                "language_requirements.ielts": [{"quote": "雅思总分6.5且写作不低于5.5", "location": "图片-视觉识别原文", "is_missing": False}],
                "application_deadline": [{"quote": "网申截止2026年3月20日", "location": "图片-视觉识别原文", "is_missing": False}],
                "allow_late_language": [{"quote": "不接受补交语言成绩", "location": "图片-视觉识别原文", "is_missing": False}],
            },
            "missing_reasons": {},
            "verification_status": "AI待复核",
        },
        "missing_fields": {},
        "uncertain_fields": [],
    }
    # First call = vision transcription, second call = structured JSON extraction
    fake_sdk = _FakeOpenAIClient(
        [
            _make_completion(transcribed_text),
            _make_completion(json.dumps(extraction_json, ensure_ascii=False)),
        ]
    )
    client = DeepSeekClient(api_key="sk-test", openai_client=fake_sdk)

    result = extract_notice_with_report(
        file_name="edinburgh_screenshot.png",
        file_bytes=b"\x89PNG\r\n\x1a\nfakeimg",
        client=client,
    )

    assert result.response.mode == "LIVE_AI"
    assert result.response.draft_project is not None
    assert result.needs_manual_review is True
    assert any(VISION_REVIEW_WARNING in w for w in result.response.warnings)
    assert any(u.field_path == "视觉识别来源" for u in result.response.uncertain_fields)
    assert result.evidence_report is not None
    assert result.evidence_report.verified_quote_count == 5
    assert result.evidence_report.unverified_quote_count == 0


def test_blank_self_evaluation_form_is_rejected_as_invalid_notice() -> None:
    extraction_prompt = (PROMPTS_DIR / "extraction.txt").read_text(encoding="utf-8")
    assert "空白申请/自评表格" in extraction_prompt
    assert "拟推荐自评表" in extraction_prompt

    blank_docx_bytes = _build_blank_self_eval_docx()
    fake_sdk = _FakeOpenAIClient(
        [
            _make_completion(
                json.dumps(
                    {
                        "is_valid_exchange_notice": False,
                        "rejection_reason": "检测到空白申请/自评表格，不含交换院校及申请条件，请上传通知正文或项目条件汇总表",
                        "draft_project": None,
                        "missing_fields": {},
                        "uncertain_fields": [],
                    },
                    ensure_ascii=False,
                )
            )
        ]
    )
    client = DeepSeekClient(api_key="sk-test", openai_client=fake_sdk)

    result = extract_notice_with_report(
        file_name="中山大学本科生交换项目拟推荐自评表.docx",
        file_bytes=blank_docx_bytes,
        client=client,
    )

    assert result.is_valid_exchange_notice is False
    assert result.response.mode == "DOCUMENT_ERROR"
    assert result.response.draft_project is None
    assert "空白申请/自评表格" in result.response.message
    assert any("空白申请/自评表格" in w for w in result.response.warnings)


# ---------------------------------------------------------------------------
# 7. FastAPI Route /api/parse-notice Allowlist & Passthrough Integration Tests
# ---------------------------------------------------------------------------


def test_parse_notice_route_allows_xlsx_and_images_and_passes_manual_review_warnings(
    client: Any,
) -> None:
    # 1. Valid .xlsx upload is accepted by route allowlist and returns parsed preview + warnings
    xlsx_bytes = _build_large_xlsx_summary(row_count=22)
    xlsx_resp = client.post(
        "/api/parse-notice",
        files={
            "file": (
                "2026f_projects.xlsx",
                xlsx_bytes,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert xlsx_resp.status_code == 200
    xlsx_data = xlsx_resp.json()
    assert xlsx_data["mode"] == "UNAVAILABLE_NO_KEY"
    assert xlsx_data["needs_manual_review"] is False
    assert any(EXCEL_MULTI_PROJECT_WARNING in w for w in xlsx_data["warnings"])
    assert "[附件表: 校级一览表" in (xlsx_data["extracted_text_preview"] or "")

    # 2. Image (.png) upload is accepted by route allowlist and degrades cleanly with needs_manual_review=True
    png_resp = client.post(
        "/api/parse-notice",
        files={"file": ("notice_screenshot.png", b"\x89PNG\r\n\x1a\nfakeimg", "image/png")},
    )
    assert png_resp.status_code == 200
    png_data = png_resp.json()
    assert png_data["mode"] == "UNAVAILABLE_NO_KEY"
    assert png_data["needs_manual_review"] is True
    assert any(VISION_NO_KEY_WARNING in w for w in png_data["warnings"])

    # 3. Legacy .xls and unsupported .zip are cleanly rejected with needs_manual_review=True
    xls_resp = client.post(
        "/api/parse-notice",
        files={"file": ("legacy_table.xls", b"\xd0\xcf\x11\xe0legacy", "application/vnd.ms-excel")},
    )
    assert xls_resp.status_code == 200
    xls_data = xls_resp.json()
    assert xls_data["mode"] == "DOCUMENT_ERROR"
    assert xls_data["needs_manual_review"] is True
    assert any(".xlsx" in w for w in xls_data["warnings"])

    zip_resp = client.post(
        "/api/parse-notice",
        files={"file": ("archive.zip", b"PK\x03\x04fake", "application/zip")},
    )
    assert zip_resp.status_code == 200
    zip_data = zip_resp.json()
    assert zip_data["mode"] == "DOCUMENT_ERROR"
    assert zip_data["needs_manual_review"] is True
    assert any(".webp" in w for w in zip_data["warnings"])


# ---------------------------------------------------------------------------
# 8. Hardening Guards & Evaluation / Baseline Comparison Harness Tests
# ---------------------------------------------------------------------------


def test_health_settings_recognizes_deepseek_and_llm_env_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    monkeypatch.setenv("LLM_API_KEY", "")
    get_settings.cache_clear()
    assert get_settings().runtime_mode_summary()["mode"] == "NO_KEY_DEMO"

    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-ds-health-check")
    monkeypatch.setenv("DEEPSEEK_MODEL", "deepseek-chat")
    get_settings.cache_clear()
    summary = get_settings().runtime_mode_summary()
    assert summary["ai_online"] is True
    assert summary["mode"] == "ONLINE_AI"
    assert summary["model"] == "deepseek-chat"
    get_settings.cache_clear()


def test_extractor_truncation_warning_and_enum_drift_normalization() -> None:
    # Build a long notice exceeding MAX_EXTRACTION_INPUT_CHARS
    base_notice = load_sample_notice_text()
    long_notice = base_notice + "\n" + ("附注条款：请关注选课学分转换与保险购买要求。" * 1000)
    assert len(long_notice) > MAX_EXTRACTION_INPUT_CHARS

    drifted_payload = {
        "is_valid_exchange_notice": True,
        "rejection_reason": None,
        "draft_project": {
            "project_id": "",
            "university": "香港大学",
            "country_region": None,  # Missing required string -> fallback "待核实" + HIGH alert
            "project_type": "校际",  # Alias -> "校级"
            "academic_term": "2027秋",
            "eligible_students": {
                "all_colleges": True,
                "colleges": None,
                "majors": None,
                "grades": "2025级",  # Single string -> ["2025级"]
            },
            "gpa_requirement": {
                "min_gpa": "3.0",  # String float -> 3.0
                "scale": None,
                "scale_label": None,
            },
            "language_requirements": [
                {
                    "test_type": "雅思",  # Alias -> "IELTS"
                    "min_total": "6.5",
                    "min_subscores": {"写作": "5.5", "阅读": "待定"},
                }
            ],
            "application_deadline": "2027-01-25",
            "application_status": "报名中",  # Alias -> "开放"
            "allow_late_language": "不允许",  # Alias -> "否"
            "is_historical_batch": False,  # Bool -> "否"
            "evidence": {
                "eligible_students": [
                    {
                        "quote": "选派年级：2025级，2026级；选派专业：不限。",
                        "location": "正文第11段",
                        "is_missing": False,
                    }
                ],
                "gpa_requirement": [
                    {
                        "quote": "平均绩点3.0或以上。",
                        "location": "正文第13段",
                        "is_missing": False,
                    }
                ],
                "language_requirements.ielts": [
                    {
                        "quote": "IELTS-6.5分及以上（距离2027年9月仍在2年有效期内）。",
                        "location": "正文第15段",
                        "is_missing": False,
                    }
                ],
                "application_deadline": [
                    {
                        "quote": "2027年1月25日前，符合条件的学生填写申请表（附件1）",
                        "location": "正文第19段",
                        "is_missing": False,
                    }
                ],
                "allow_late_language": [
                    {
                        "quote": None,
                        "location": "正文第19段未见补交说明",
                        "is_missing": True,
                        "missing_reason": "原文未提及",
                    }
                ],
            },
        },
        "missing_fields": {},
        "uncertain_fields": [],
    }

    fake_sdk = _FakeOpenAIClient([_make_completion(json.dumps(drifted_payload, ensure_ascii=False))])
    ai_client = DeepSeekClient(api_key="sk-test", openai_client=fake_sdk)

    res = extract_notice_with_report(
        raw_text=long_notice,
        reference_date=date(2026, 12, 28),
        client=ai_client,
    )
    resp = res.response

    assert resp.mode == "LIVE_AI"
    assert resp.draft_project is not None
    assert resp.draft_project.project_type.value == "校级"
    assert resp.draft_project.application_status.value == "开放"
    assert resp.draft_project.allow_late_language.value == "否"
    assert resp.draft_project.is_historical_batch.value == "否"
    assert resp.draft_project.country_region == "待核实"
    assert resp.draft_project.gpa_requirement is not None
    assert resp.draft_project.gpa_requirement.min_gpa == 3.0
    assert resp.draft_project.language_requirements is not None
    assert resp.draft_project.language_requirements[0].test_type == "IELTS"
    assert resp.draft_project.language_requirements[0].min_subscores == {"writing": 5.5}

    # Truncation + missing required string must force manual review & warnings
    assert resp.needs_manual_review is True
    assert any("超过单次 AI 抽取长度上限" in w for w in resp.warnings)
    uncertain_paths = {u.field_path for u in resp.uncertain_fields}
    assert "全文截断" in uncertain_paths
    assert "country_region" in uncertain_paths


def test_verify_project_evidence_rejects_fabricated_conflict_quotes_when_source_provided() -> None:
    projects = _load_fixture_projects()
    proj = projects[0].model_copy(deep=True)
    # Mark gpa_requirement evidence as conflicting with fabricated quotes not in source_text
    for ev in proj.evidence["gpa_requirement"]:
        ev.conflict_flag = True
        ev.quote = "编造的冲突条款：要求 GPA 必须达到 3.95/4.0。"

    report = verify_project_evidence(
        proj,
        required_fields=["gpa_requirement"],
        source_text="本项目真实要求累计 GPA 不低于 3.3/4.0，无挂科记录。",
    )
    assert report.passed is False
    assert report.unverified_count == 1
    assert report.items[0].status == "UNVERIFIED"


def test_evaluator_extraction_and_baseline_comparison_offline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. Template manifest round-trip
    tpl_path = write_manifest_template(tmp_path / "manifest.json")
    loaded = load_eval_manifest(tpl_path)
    assert len(loaded) == 2
    assert loaded[0].expect_valid_notice is True
    assert loaded[1].expect_valid_notice is False

    # 2. Field scoring handles fair aliases & catches hallucinated missing fields
    demo_cases = build_demo_eval_cases()
    gold_proj = demo_cases[0].gold_project
    assert gold_proj is not None
    scores_same = score_extracted_project(gold_proj, gold_proj)
    assert all(s.matched for s in scores_same)

    hallucinated_pred = dict(gold_proj)
    hallucinated_pred["language_deadline"] = "2026-04-30"  # gold is None
    scores_diff = score_extracted_project(hallucinated_pred, gold_proj)
    lang_dl_score = next(s for s in scores_diff if s.field_name == "language_deadline")
    assert lang_dl_score.matched is False

    # 3. Extraction benchmark run (1 positive notice + 1 blank form negative)
    pos_extraction_json = {
        "is_valid_exchange_notice": True,
        "rejection_reason": None,
        "draft_project": {
            **gold_proj,
            "evidence": {
                "eligible_students": [
                    {
                        "quote": "面向全校全日制在读二、三年级本科生（含岭南学院等各专业学院），政治思想表现良好。",
                        "location": "正文第6段",
                        "is_missing": False,
                    }
                ],
                "gpa_requirement": [
                    {
                        "quote": "累计平均学分绩点（GPA）不低于 3.2/4.0，无未通过必修课程记录。",
                        "location": "正文第7段",
                        "is_missing": False,
                    }
                ],
                "language_requirements.ielts": [
                    {
                        "quote": "雅思（学术类）总分不低于 6.5，且听说读写各单项不低于 5.5（或托福 iBT 总分不低于 92，各单项不低于 20）。",
                        "location": "正文第8段",
                        "is_missing": False,
                        "conflict_flag": True,
                    },
                    {
                        "quote": "选修商学院（Business School）课程者，外方可能额外要求雅思单项不低于 6.0，请申报前自行核查外方官网最新课程门槛。",
                        "location": "正文第15段",
                        "is_missing": False,
                        "conflict_flag": True,
                    },
                ],
                "application_deadline": [
                    {
                        "quote": "校内网申截止时间为 2026 年 3 月 20 日 17:00。",
                        "location": "正文第12段",
                        "is_missing": False,
                    }
                ],
                "allow_late_language": [
                    {
                        "quote": "报名时须同时提交有效语言成绩单，原则上不接受截止后补交语言成绩。",
                        "location": "正文第12段",
                        "is_missing": False,
                    }
                ],
                "exchange_period": [
                    {
                        "quote": "交换学习期限为 2026 年 9 月至 2026 年 12 月（2026 年秋季一学期）。",
                        "location": "正文第10段",
                        "is_missing": False,
                    }
                ],
            },
        },
        "missing_fields": {"language_deadline": "原文未提及"},
        "uncertain_fields": [],
    }
    neg_rejection_json = {
        "is_valid_exchange_notice": False,
        "rejection_reason": "检测到空白申请/自评表格，不含交换院校及申请条件",
        "draft_project": None,
        "missing_fields": {},
        "uncertain_fields": [],
    }
    fake_eval_sdk = _FakeOpenAIClient(
        [
            _make_completion(json.dumps(pos_extraction_json, ensure_ascii=False)),
            _make_completion(json.dumps(neg_rejection_json, ensure_ascii=False)),
        ]
    )
    eval_client = DeepSeekClient(api_key="sk-eval-test", openai_client=fake_eval_sdk)
    eval_report = evaluate_extraction_cases(demo_cases, client=eval_client)

    assert eval_report.total_cases == 2
    assert eval_report.overall_field_accuracy == 1.0
    assert eval_report.meets_accuracy_target is True
    assert eval_report.total_unguarded_hard_fields == 0
    assert eval_report.negative_rejection_accuracy == 1.0
    md_eval = render_extraction_markdown(eval_report)
    assert "关键字段提取准确率" in md_eval
    assert "100.0%" in md_eval

    # 4. Control experiment: Generic LLM (wrong status + fabricated quote) vs ExchangePilot
    generic_baseline_json = {
        "overall_status": "ELIGIBLE",  # Wrong! Default profile has IELTS 6.0 < 6.5
        "reason": "GPA 达到 3.2，基本满足申请条件。",
        "extracted_fields": {
            "university": "爱丁堡大学",
            "country_region": "英国",
            "project_type": "校级",
            "academic_term": "2026秋",
            "gpa_requirement": {"min_gpa": 3.2, "scale": 4.0},
            "application_deadline": "2026-03-20",
        },
        "cited_quotes": {
            "gpa_requirement": "不存在的编造摘录：要求绩点达到 3.2 并附两封推荐信。",
        },
    }
    fake_cmp_sdk = _FakeOpenAIClient(
        [
            _make_completion(json.dumps(generic_baseline_json, ensure_ascii=False)),
            _make_completion(json.dumps(pos_extraction_json, ensure_ascii=False)),
        ]
    )
    cmp_client = DeepSeekClient(api_key="sk-cmp-test", openai_client=fake_cmp_sdk)
    cmp_report = run_baseline_comparison(demo_cases, profile=load_default_profile(), client=cmp_client)

    assert cmp_report.generic_llm.verdict_accuracy == 0.0
    assert cmp_report.generic_llm.ungrounded_claim_rate > 0.0
    assert cmp_report.exchangepilot.verdict_accuracy == 1.0
    assert cmp_report.exchangepilot.ungrounded_claim_rate == 0.0
    md_cmp = render_comparison_markdown(cmp_report)
    assert "通用大模型 vs ExchangePilot" in md_cmp
    assert "100.0%" in md_cmp

    # 5. Smoke check without API key never fakes live results
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    monkeypatch.setenv("LLM_API_KEY", "")
    smoke = run_live_smoke_check()
    assert smoke["text_key_configured"] is False
    assert smoke["text_smoke"]["ok"] is False


def test_c_d_alignment_jlpt_topik_aliases_prompt_and_planner_conflicts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. Extraction prompt preserves Module D exam types & special restriction keywords
    extraction_prompt = (PROMPTS_DIR / "extraction.txt").read_text(encoding="utf-8")
    for token in ("JLPT", "TOPIK", "Duolingo", "不接受拼分", "不接受家考", "第二专业"):
        assert token in extraction_prompt

    # 2. Extractor normalizes JLPT / TOPIK / 多邻国英语测试 / 新托福 aliases cleanly
    notice = (
        "关于选拔2026年秋季学期赴东京大学与首尔国立大学交换生的通知\n"
        "面向全校2024级本科生，GPA不低于3.3/4.0，语言要求日语能力考120分或韩国语能力考试5级或多邻国英语测试120分，不接受家考。\n"
        "报名截止2026年3月20日，原则上不允许补交语言成绩。"
    )
    payload = {
        "is_valid_exchange_notice": True,
        "rejection_reason": None,
        "draft_project": {
            "project_id": "SESSION-CD-ALIGN",
            "university": "东京大学",
            "country_region": "日本",
            "project_type": "校级",
            "academic_term": "2026秋",
            "eligible_students": {
                "all_colleges": True,
                "colleges": [],
                "majors": [],
                "grades": ["大二"],
                "raw_text": "面向全校2024级本科生",
            },
            "gpa_requirement": {"min_gpa": 3.3, "scale": 4.0, "scale_label": "4.0分制"},
            "language_requirements": [
                {"test_type": "日语能力考", "min_total": 120, "min_subscores": {}, "raw_text": "日语能力考120分，不接受家考"},
                {"test_type": "韩国语能力考试", "min_total": 5, "min_subscores": {}, "raw_text": "韩国语能力考试5级"},
                {"test_type": "多邻国英语测试", "min_total": 120, "min_subscores": {}, "raw_text": "多邻国英语测试120分"},
            ],
            "application_deadline": "2026-03-20",
            "application_status": "开放",
            "allow_late_language": "否",
            "is_historical_batch": "否",
            "evidence": {
                "eligible_students": [{"quote": "面向全校2024级本科生", "location": "正文第2段", "is_missing": False}],
                "gpa_requirement": [{"quote": "GPA不低于3.3/4.0", "location": "正文第2段", "is_missing": False}],
                "language_requirements": [{"quote": "语言要求日语能力考120分或韩国语能力考试5级或多邻国英语测试120分，不接受家考", "location": "正文第2段", "is_missing": False}],
                "application_deadline": [{"quote": "报名截止2026年3月20日", "location": "正文第3段", "is_missing": False}],
                "allow_late_language": [{"quote": "原则上不允许补交语言成绩", "location": "正文第3段", "is_missing": False}],
            },
        },
        "missing_fields": {},
        "uncertain_fields": [],
    }
    fake_sdk = _FakeOpenAIClient([_make_completion(json.dumps(payload, ensure_ascii=False))])
    res = extract_notice_with_report(
        raw_text=notice,
        client=DeepSeekClient(api_key="sk-test", openai_client=fake_sdk),
    )
    assert res.response.draft_project is not None
    types = [opt.test_type for opt in (res.response.draft_project.language_requirements or [])]
    assert types == ["JLPT", "TOPIK", "Duolingo"]

    # 3. Planner offline template surfaces dedicated guidance for SCORE_EXPIRED & TIGHT_DEADLINE
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    monkeypatch.setenv("LLM_API_KEY", "")
    profile = load_default_profile()
    projects = _load_fixture_projects()
    eval_resp = evaluate_projects(profile, projects)
    tl_resp = analyze_timeline(profile, projects)
    tl_resp.conflicts.extend(
        [
            TimelineConflict(
                conflict_id="score-expired-demo",
                conflict_type="SCORE_EXPIRED",
                severity=RiskLevel.HIGH,
                project_ids=["DEMO-SYSU-2026F-01"],
                title="已有 IELTS 成绩将在申报节点前过期",
                detail="成绩有效期早于派出开始日。",
                needs_verification=False,
                evidence_keys=["exchange_period"],
            ),
            TimelineConflict(
                conflict_id="close-deadlines-demo",
                conflict_type="TIGHT_DEADLINE",
                severity=RiskLevel.MEDIUM,
                project_ids=["DEMO-SYSU-2026F-01", "DEMO-SYSU-2026F-03"],
                title="志愿网申截止日过于接近",
                detail="两个志愿仅相隔 5 天。",
                needs_verification=False,
                evidence_keys=["application_deadline"],
            ),
        ]
    )
    plan_out = generate_plan(
        profile=profile,
        eligibility_result=eval_resp,
        timeline_result=tl_resp,
        projects=projects,
    )
    inf_ids = {item.item_id for item in plan_out.ai_inferences}
    assert "tpl-inf-score-expired" in inf_ids
    assert "tpl-inf-tight-deadline" in inf_ids


def test_deepseek_client_disables_thinking_in_json_mode_with_400_fallback_and_token_escalation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DEEPSEEK_ENABLE_THINKING", raising=False)

    # 1. Non-reasoner DeepSeek model passes extra_body={"thinking": {"type": "disabled"}};
    #    if a compatible provider rejects extra_body with HTTP 400, retry cleanly without it.
    import httpx
    from openai import BadRequestError

    recorded_kwargs: list[dict[str, Any]] = []

    class _Provider400ThenTruncatedThenOk:
        def __init__(self) -> None:
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))
            self._call_no = 0

        def _create(self, **kwargs: Any) -> Any:
            recorded_kwargs.append(dict(kwargs))
            self._call_no += 1
            if self._call_no == 1:
                req = httpx.Request("POST", "https://api.example.com/v1/chat/completions")
                resp = httpx.Response(400, request=req)
                raise BadRequestError("unknown parameter extra_body.thinking", response=resp, body=None)
            if self._call_no == 2:
                return _make_completion('{"truncated": ', finish_reason="length")
            return _make_completion('{"status": "ok"}', finish_reason="stop")

    client = DeepSeekClient(
        api_key="sk-test-thinking",
        model="deepseek-flash",
        openai_client=_Provider400ThenTruncatedThenOk(),
    )
    res = client.chat_json(
        system_prompt="Return JSON.",
        user_prompt="Hello",
        max_tokens=4096,
        max_retries=2,
    )
    assert res.ok is True
    assert res.data == {"status": "ok"}
    # Call 1 had thinking disabled; Call 2 dropped extra_body after 400; Call 3 escalated max_tokens
    assert recorded_kwargs[0].get("extra_body") == {"thinking": {"type": "disabled"}}
    assert "extra_body" not in recorded_kwargs[1]
    assert recorded_kwargs[2]["max_tokens"] > 4096

    # 2. Reasoner model does NOT disable thinking
    reasoner = DeepSeekClient(api_key="sk-test-reasoner", model="deepseek-reasoner")
    assert reasoner._should_disable_thinking() is False


def test_extractor_filters_non_grade_degree_labels_and_scoreless_language_placeholders() -> None:
    notice = (
        "旅游学院关于选派本科生及研究生于2026年秋季学期赴日本立教大学交流学习的通知\n"
        "选派对象：旅游学院全日制本科生、全日制研究生；选派专业：旅游管理、酒店管理。\n"
        "语言要求：须具有较好的英语或日语听说读写能力。\n"
        "报名截止：2026年2月8日前。"
    )
    payload = {
        "is_valid_exchange_notice": True,
        "rejection_reason": None,
        "draft_project": {
            "project_id": "SESSION-NORM-GUARD",
            "university": "立教大学",
            "country_region": "日本",
            "project_type": "院级",
            "academic_term": "2026秋",
            "eligible_students": {
                "all_colleges": False,
                "colleges": ["旅游学院"],
                "majors": ["旅游管理", "酒店管理"],
                "grades": ["本科生", "研究生"],
                "raw_text": "旅游学院全日制本科生、全日制研究生",
            },
            "gpa_requirement": None,
            "language_requirements": [
                {"test_type": "其他", "min_total": None, "min_subscores": {}, "raw_text": "较好的英语或日语听说读写能力"},
                {"test_type": "未知", "min_total": None, "min_subscores": {}, "raw_text": "未指定考试"},
            ],
            "application_deadline": "2026-02-08",
            "application_status": "截止",
            "allow_late_language": "未知",
            "is_historical_batch": "否",
            "evidence": {
                "eligible_students": [{"quote": "旅游学院全日制本科生、全日制研究生", "location": "正文第2段", "is_missing": False}],
                "application_deadline": [{"quote": "2026年2月8日前", "location": "正文第4段", "is_missing": False}],
            },
        },
        "missing_fields": {},
        "uncertain_fields": [],
    }
    fake_sdk = _FakeOpenAIClient([_make_completion(json.dumps(payload, ensure_ascii=False))])
    res = extract_notice_with_report(
        raw_text=notice,
        client=DeepSeekClient(api_key="sk-test-norm", openai_client=fake_sdk),
    )
    assert res.response.draft_project is not None
    assert res.response.draft_project.eligible_students is not None
    assert res.response.draft_project.eligible_students.grades == []
    assert res.response.draft_project.language_requirements is None
    assert "language_requirements" in res.response.draft_project.missing_reasons


def test_extractor_reconciles_historical_batch_from_exchange_end_ym_and_normalizes_jlpt_level() -> None:
    notice = (
        "旅游学院关于选派本科生于2027年春季学期赴日本早稻田大学交流学习的通知\n"
        "学习时间：2027年3月至2027年7月。\n"
        "选派对象：旅游学院全日制本科生；语言要求：JLPT N2 及以上或 TOPIK 5级。\n"
        "报名截止：2026年10月10日前。"
    )
    payload = {
        "is_valid_exchange_notice": True,
        "rejection_reason": None,
        "draft_project": {
            "project_id": "SESSION-DATE-LVL",
            "university": "早稻田大学",
            "country_region": "日本",
            "project_type": "院级",
            "academic_term": "2027春",
            "eligible_students": {
                "all_colleges": False,
                "colleges": ["旅游学院"],
                "majors": [],
                "grades": [],
                "raw_text": "旅游学院全日制本科生",
            },
            "gpa_requirement": None,
            "language_requirements": [
                {"test_type": "JLPT N2", "min_total": None, "min_level": "n2", "min_subscores": {}, "raw_text": "JLPT N2 及以上"},
                {"test_type": "TOPIK", "min_total": None, "min_level": "5", "min_subscores": {}, "raw_text": "TOPIK 5级"},
            ],
            "application_deadline": "2026-10-10",
            "application_status": "截止",
            "allow_late_language": "未知",
            "exchange_period": {"start_ym": "2027-03", "end_ym": "2027-07", "raw_text": "2027年3月至2027年7月"},
            "is_historical_batch": "是",  # Model wrongly marked ongoing/future term as historical
            "evidence": {
                "eligible_students": [{"quote": "旅游学院全日制本科生", "location": "正文第3段", "is_missing": False}],
                "language_requirements": [{"quote": "语言要求：JLPT N2 及以上或 TOPIK 5级", "location": "正文第3段", "is_missing": False}],
                "application_deadline": [{"quote": "报名截止：2026年10月10日前", "location": "正文第4段", "is_missing": False}],
            },
        },
        "missing_fields": {},
        "uncertain_fields": [],
    }
    fake_sdk = _FakeOpenAIClient([_make_completion(json.dumps(payload, ensure_ascii=False))])
    res = extract_notice_with_report(
        raw_text=notice,
        client=DeepSeekClient(api_key="sk-test-date-lvl", openai_client=fake_sdk),
    )
    proj = res.response.draft_project
    assert proj is not None
    assert proj.is_historical_batch.value == "否"
    assert proj.language_requirements is not None
    assert proj.language_requirements[0].test_type == "JLPT"
    assert proj.language_requirements[0].min_level == "N2"
    assert proj.language_requirements[1].test_type == "TOPIK"
    assert proj.language_requirements[1].min_level == "5级"


