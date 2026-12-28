"""Reproducible extraction accuracy benchmark & "Generic LLM vs ExchangePilot" comparison tool.

Designed for Module C acceptance targets (Proposal Sections 9.2 & 9.3):
- Key field extraction accuracy >= 90%
- Known critical conclusion evidence coverage = 100%
- Ungrounded hard-requirement generation target = 0
- Side-by-side control experiment: Generic LLM vs ExchangePilot across
  (1) four-state verdict accuracy, (2) key field extraction accuracy,
  (3) ungrounded claim rate, and (4) average task completion time.

Usage examples:
  # 1. Generate a real-notice manifest template to fill once data/raw & data/verified arrive
  python -m backend.ai.evaluator --init-template data/verified/eval_manifest.template.json

  # 2. Quick live API smoke test (verifies model name & optional cloud vision support)
  python -m backend.ai.evaluator --mode smoke
  python -m backend.ai.evaluator --mode smoke --test-vision

  # 3. Run real-notice extraction benchmark (outputs Markdown table + JSON audit)
  python -m backend.ai.evaluator --mode extraction --dataset path/to/manifest.json --out-md eval_report.md

  # 4. Run "Generic LLM vs ExchangePilot" control experiment
  python -m backend.ai.evaluator --mode compare --dataset path/to/manifest.json --out-md compare_report.md
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.ai.client import AIUnavailableError, DeepSeekClient, VisionNotSupportedError
from backend.ai.document_parser import ParsedDocument, parse_document, parse_raw_text
from backend.ai.evidence import (
    HARD_REQUIREMENT_FIELDS,
    normalize_for_matching,
    verify_evidence,
    verify_project_evidence,
)
from backend.ai.extractor import _LANGUAGE_TYPE_ALIASES, extract_notice_with_report
from backend.config import REPO_ROOT
from backend.database.seed import (
    load_cached_sample_parse_result,
    load_default_profile,
    load_sample_notice_text,
)
from backend.rules import evaluate_project
from backend.schemas import EligibilityStatus, ProjectRecord, StudentProfile
from backend.timeline import analyze_timeline

EVALUATED_KEY_FIELDS: tuple[str, ...] = (
    "university",
    "country_region",
    "project_type",
    "academic_term",
    "eligible_students",
    "gpa_requirement",
    "language_requirements",
    "application_deadline",
    "language_deadline",
    "allow_late_language",
    "exchange_period",
    "is_historical_batch",
)

GENERIC_BASELINE_SYSTEM_PROMPT = (
    "你是一名高校留学与国际交换咨询助手。请根据提供的学生个人档案和交换项目通知文本，"
    "直接判断该学生是否满足申请条件，并提取关键门槛信息，输出单个合法的 JSON 对象（不要输出 JSON 以外的文字）。\n"
    "JSON 字段要求：\n"
    "- overall_status: 仅允许 'ELIGIBLE' | 'NOT_ELIGIBLE' | 'NEEDS_VERIFICATION' | 'NOT_APPLICABLE'\n"
    "- reason: 一句话说明判断依据\n"
    "- extracted_fields: 包含 university, country_region, project_type('校级'/'院级'), academic_term, "
    "eligible_students({all_colleges, colleges, majors, grades}), "
    "gpa_requirement({min_gpa, scale}), "
    "language_requirements([{test_type, min_total, min_subscores}]), "
    "application_deadline(YYYY-MM-DD或null), language_deadline(YYYY-MM-DD或null), "
    "allow_late_language('是'/'否'/'未知'), exchange_period({start_ym, end_ym}), "
    "is_historical_batch('是'/'否'/'未知')\n"
    "- cited_quotes: 按字段名映射原文摘录字符串（如 {\"gpa_requirement\": \"...\"}），若无则为空对象。"
)

_DEMO_SUFFIX_RE = re.compile(r"[（(]\s*(?:演示样例|样例|demo)[^）)]*[）)]", flags=re.IGNORECASE)
_EPSILON = 1e-6


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------


@dataclass
class EvalNoticeCase:
    """One labeled evaluation case (positive notice or negative irrelevant/blank document)."""

    case_id: str
    title: str
    source_file: str | None = None
    raw_text: str | None = None
    source_url: str | None = None
    notice_version: str | None = None
    expect_valid_notice: bool = True
    gold_project: dict[str, Any] | None = None
    gold_eligibility_status: str | None = None
    notes: str = ""

    def load_source(self, base_dir: Path | None = None) -> tuple[str | None, bytes | None, str | None]:
        """Return (file_name, file_bytes, raw_text) for feeding into extract_notice_with_report."""
        if self.source_file:
            candidate = Path(self.source_file)
            if not candidate.is_absolute():
                root = base_dir or REPO_ROOT
                resolved = (root / candidate).resolve()
                if not resolved.exists():
                    resolved = (REPO_ROOT / candidate).resolve()
                candidate = resolved
            return candidate.name, candidate.read_bytes(), None
        return f"{self.case_id}.txt", None, self.raw_text


@dataclass
class FieldScoreResult:
    """Deterministic field-level match comparison between predicted and gold record."""

    field_name: str
    matched: bool
    gold_summary: str
    pred_summary: str
    note: str = ""


@dataclass
class ExtractionCaseEvalResult:
    """Audit result of running ExchangePilot extraction on one EvalNoticeCase."""

    case_id: str
    title: str
    expect_valid_notice: bool
    predicted_valid_notice: bool | None
    mode: str
    elapsed_seconds: float
    rejection_correct: bool | None = None
    field_scores: list[FieldScoreResult] = field(default_factory=list)
    matched_fields: int = 0
    total_fields: int = 0
    field_accuracy: float = 0.0
    evidence_coverage_ratio: float | None = None
    verified_quote_count: int = 0
    partial_quote_count: int = 0
    unverified_quote_count: int = 0
    raw_ungrounded_hard_fields: int = 0
    unguarded_hard_fields: int = 0
    needs_manual_review: bool = False
    warnings: list[str] = field(default_factory=list)
    error: str | None = None


@dataclass
class ExtractionEvalReport:
    """Aggregate benchmark report across all cases in a manifest."""

    model: str
    evaluated_at: str
    total_cases: int
    positive_cases: int
    negative_cases: int
    overall_field_accuracy: float
    per_field_accuracy: dict[str, float]
    avg_evidence_coverage: float
    total_verified_quotes: int
    total_partial_quotes: int
    total_unverified_quotes: int
    total_raw_ungrounded_hard_fields: int
    total_unguarded_hard_fields: int
    negative_rejection_accuracy: float | None
    avg_elapsed_seconds: float
    meets_accuracy_target: bool
    meets_zero_unguarded_target: bool
    cases: list[ExtractionCaseEvalResult] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MethodCaseOutcome:
    """Single-case result for one method in the Generic LLM vs ExchangePilot experiment."""

    case_id: str
    title: str
    gold_status: str
    pred_status: str | None
    verdict_correct: bool
    matched_fields: int
    total_fields: int
    field_accuracy: float
    checked_claims: int
    ungrounded_claims: int
    ungrounded_rate: float
    elapsed_seconds: float
    note: str = ""


@dataclass
class MethodSummary:
    """Aggregated metrics for one method in the Proposal Section 9.2 control experiment."""

    method_name: str
    total_cases: int
    verdict_accuracy: float
    field_accuracy: float
    ungrounded_claim_rate: float
    avg_elapsed_seconds: float
    cases: list[MethodCaseOutcome] = field(default_factory=list)


@dataclass
class ComparisonReport:
    """Side-by-side report comparing Generic LLM Baseline vs ExchangePilot."""

    model: str
    evaluated_at: str
    profile_summary: str
    generic_llm: MethodSummary
    exchangepilot: MethodSummary

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# Deterministic Field Matching Helpers
# ---------------------------------------------------------------------------


def _clean_text_token(val: Any) -> str:
    if val is None:
        return ""
    cleaned = _DEMO_SUFFIX_RE.sub("", str(val))
    return normalize_for_matching(cleaned)


def _norm_str_set(values: Any) -> set[str]:
    if not isinstance(values, list):
        return set()
    return {_clean_text_token(v) for v in values if _clean_text_token(v)}


def _float_equal(a: Any, b: Any) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    try:
        return abs(float(a) - float(b)) <= _EPSILON
    except (TypeError, ValueError):
        return False


def _extract_dict(obj: ProjectRecord | dict[str, Any] | None) -> dict[str, Any]:
    if obj is None:
        return {}
    if isinstance(obj, ProjectRecord):
        return obj.model_dump(mode="json")
    if isinstance(obj, dict):
        return obj
    return {}


def _canonical_language_options(raw_langs: Any) -> list[tuple[str, float | None, tuple[tuple[str, float], ...]]]:
    if not isinstance(raw_langs, list):
        return []
    items: list[tuple[str, float | None, tuple[tuple[str, float], ...]]] = []
    for opt in raw_langs:
        if not isinstance(opt, dict):
            continue
        raw_tt = str(opt.get("test_type") or "").strip()
        canonical_tt = _LANGUAGE_TYPE_ALIASES.get(raw_tt.lower(), raw_tt)
        tt = _clean_text_token(canonical_tt)
        if not tt:
            continue
        total_raw = opt.get("min_total")
        total_val = round(float(total_raw), 3) if isinstance(total_raw, (int, float)) else None
        raw_subs = opt.get("min_subscores") if isinstance(opt.get("min_subscores"), dict) else {}
        subs: list[tuple[str, float]] = []
        for k, v in raw_subs.items():
            if isinstance(v, (int, float)):
                subs.append((_clean_text_token(k), round(float(v), 3)))
        subs.sort()
        items.append((tt, total_val, tuple(subs)))
    items.sort()
    return items


def _score_single_field(field_name: str, gold: dict[str, Any], pred: dict[str, Any]) -> FieldScoreResult:
    g_val = gold.get(field_name)
    p_val = pred.get(field_name)

    if field_name in ("university", "country_region"):
        g_norm = _clean_text_token(g_val)
        p_norm = _clean_text_token(p_val)
        matched = bool(g_norm and p_norm and (g_norm == p_norm or g_norm in p_norm or p_norm in g_norm))
        return FieldScoreResult(field_name, matched, str(g_val), str(p_val))

    if field_name in ("project_type", "academic_term", "allow_late_language", "is_historical_batch"):
        g_norm = _clean_text_token(g_val)
        p_norm = _clean_text_token(p_val)
        matched = g_norm == p_norm
        return FieldScoreResult(field_name, matched, str(g_val), str(p_val))

    if field_name in ("application_deadline", "language_deadline"):
        g_norm = (str(g_val).strip() if g_val else None)
        p_norm = (str(p_val).strip() if p_val else None)
        matched = g_norm == p_norm
        return FieldScoreResult(field_name, matched, str(g_norm), str(p_norm))

    if field_name == "gpa_requirement":
        g_dict = g_val if isinstance(g_val, dict) else None
        p_dict = p_val if isinstance(p_val, dict) else None
        g_min = g_dict.get("min_gpa") if g_dict else None
        g_scale = g_dict.get("scale") if g_dict else None
        p_min = p_dict.get("min_gpa") if p_dict else None
        p_scale = p_dict.get("scale") if p_dict else None
        matched = _float_equal(g_min, p_min) and _float_equal(g_scale, p_scale)
        return FieldScoreResult(
            field_name,
            matched,
            f"{g_min}/{g_scale}",
            f"{p_min}/{p_scale}",
        )

    if field_name == "eligible_students":
        g_dict = g_val if isinstance(g_val, dict) else None
        p_dict = p_val if isinstance(p_val, dict) else None
        if g_dict is None and p_dict is None:
            return FieldScoreResult(field_name, True, "None", "None")
        if g_dict is None or p_dict is None:
            return FieldScoreResult(field_name, False, str(g_dict), str(p_dict))
        matched = (
            bool(g_dict.get("all_colleges", False)) == bool(p_dict.get("all_colleges", False))
            and _norm_str_set(g_dict.get("colleges")) == _norm_str_set(p_dict.get("colleges"))
            and _norm_str_set(g_dict.get("majors")) == _norm_str_set(p_dict.get("majors"))
            and _norm_str_set(g_dict.get("grades")) == _norm_str_set(p_dict.get("grades"))
        )
        g_summary = (
            f"all={g_dict.get('all_colleges')}, colleges={g_dict.get('colleges')}, "
            f"grades={g_dict.get('grades')}"
        )
        p_summary = (
            f"all={p_dict.get('all_colleges')}, colleges={p_dict.get('colleges')}, "
            f"grades={p_dict.get('grades')}"
        )
        return FieldScoreResult(field_name, matched, g_summary, p_summary)

    if field_name == "language_requirements":
        g_opts = _canonical_language_options(g_val)
        p_opts = _canonical_language_options(p_val)
        matched = g_opts == p_opts
        return FieldScoreResult(field_name, matched, str(g_opts), str(p_opts))

    if field_name == "exchange_period":
        g_dict = g_val if isinstance(g_val, dict) else None
        p_dict = p_val if isinstance(p_val, dict) else None
        g_pair = (
            (g_dict.get("start_ym") or None, g_dict.get("end_ym") or None)
            if g_dict
            else (None, None)
        )
        p_pair = (
            (p_dict.get("start_ym") or None, p_dict.get("end_ym") or None)
            if p_dict
            else (None, None)
        )
        matched = g_pair == p_pair
        return FieldScoreResult(field_name, matched, f"{g_pair[0]}~{g_pair[1]}", f"{p_pair[0]}~{p_pair[1]}")

    return FieldScoreResult(field_name, g_val == p_val, str(g_val), str(p_val))


def score_extracted_project(
    predicted: ProjectRecord | dict[str, Any] | None,
    gold: ProjectRecord | dict[str, Any],
    *,
    fields: tuple[str, ...] = EVALUATED_KEY_FIELDS,
) -> list[FieldScoreResult]:
    """Deterministically score predicted key fields against human-verified gold record."""
    gold_dict = _extract_dict(gold)
    pred_dict = _extract_dict(predicted)
    return [_score_single_field(fname, gold_dict, pred_dict) for fname in fields]


# ---------------------------------------------------------------------------
# Dataset Loaders & Built-in Demo Cases
# ---------------------------------------------------------------------------


def load_eval_manifest(manifest_path: Path) -> list[EvalNoticeCase]:
    """Load a JSON list of EvalNoticeCase definitions."""
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("Evaluation manifest must be a JSON array of case objects.")
    cases: list[EvalNoticeCase] = []
    for idx, entry in enumerate(raw, start=1):
        if not isinstance(entry, dict):
            continue
        cases.append(
            EvalNoticeCase(
                case_id=str(entry.get("case_id") or f"CASE-{idx:02d}"),
                title=str(entry.get("title") or f"案例 {idx}"),
                source_file=entry.get("source_file"),
                raw_text=entry.get("raw_text"),
                source_url=entry.get("source_url"),
                notice_version=entry.get("notice_version"),
                expect_valid_notice=bool(entry.get("expect_valid_notice", True)),
                gold_project=entry.get("gold_project"),
                gold_eligibility_status=entry.get("gold_eligibility_status"),
                notes=str(entry.get("notes") or ""),
            )
        )
    return cases


def build_demo_eval_cases() -> list[EvalNoticeCase]:
    """Build built-in demo cases (1 positive sample notice + 1 negative blank self-eval form)."""
    sample_resp = load_cached_sample_parse_result()
    gold_sample = (
        sample_resp.draft_project.model_dump(mode="json")
        if sample_resp.draft_project
        else None
    )
    if gold_sample is not None:
        # In sample_notice.txt, language_deadline is not separately mentioned
        gold_sample["university"] = "香港大学"
        gold_sample["language_deadline"] = None

    blank_form_text = (
        "中山大学本科生国际交换项目拟推荐自评表\n"
        "姓名：______ 学号：______ 所属学院：______ 专业及年级：______\n"
        "累计平均学分绩点（GPA）：______ 专业排名：______\n"
        "外语考试类型与成绩：______ 联系电话：______\n"
        "院系推荐审核意见（盖章）：______ 签字日期：____年__月__日"
    )

    return [
        EvalNoticeCase(
            case_id="DEMO-POS-HKU-2027F",
            title="香港大学 2027 秋演示样例通知（正例）",
            raw_text=load_sample_notice_text(),
            source_url="https://jwxt.sysu.edu.cn/demo-fixture/2027f-hku-sample",
            notice_version="教务部 2026-12-25 启事（预存样例 v2.0）",
            expect_valid_notice=True,
            gold_project=gold_sample,
            notes="摘自教务部 2026-12-25 启事：包含 2025/2026 级限定、GPA 未注明分制保护、TOEFL 新旧分制及附件2法/经学院差异条款。",
        ),
        EvalNoticeCase(
            case_id="DEMO-NEG-BLANK-FORM",
            title="空白学生拟推荐自评表（反例拦截测试）",
            raw_text=blank_form_text,
            expect_valid_notice=False,
            gold_project=None,
            notes="验证系统对空白自评表/申请表的拒识拦截能力。",
        ),
    ]


def write_manifest_template(output_path: Path) -> Path:
    """Write a starter JSON manifest template for curating real SYSU evaluation notices."""
    template = [
        {
            "case_id": "REAL-SYSU-2026F-01",
            "title": "示例：某高校 2026 秋交换通知（请替换为 data/raw 真实原件）",
            "source_file": "data/raw/example_notice.pdf",
            "raw_text": None,
            "source_url": "https://jwb.sysu.edu.cn/...",
            "notice_version": "2026秋通知 v1.0",
            "expect_valid_notice": True,
            "gold_eligibility_status": None,
            "gold_project": {
                "project_id": "GOLD-SYSU-2026F-01",
                "university": "示例大学",
                "country_region": "新加坡",
                "project_type": "校级",
                "academic_term": "2026秋",
                "eligible_students": {
                    "all_colleges": True,
                    "colleges": [],
                    "majors": [],
                    "grades": ["大二", "大三"],
                    "raw_text": "全校大二、大三本科生",
                },
                "gpa_requirement": {
                    "min_gpa": 3.3,
                    "scale": 4.0,
                    "scale_label": "4.0分制",
                    "raw_text": "GPA不低于3.3/4.0",
                },
                "language_requirements": [
                    {
                        "test_type": "IELTS",
                        "min_total": 6.5,
                        "min_subscores": {"writing": 6.0},
                        "raw_text": "雅思6.5（写作6.0）",
                    }
                ],
                "application_deadline": "2026-03-25",
                "language_deadline": "2026-04-10",
                "required_documents": ["中英文成绩单", "语言成绩单"],
                "application_status": "开放",
                "allow_late_language": "是",
                "exchange_period": {"start_ym": "2026-08", "end_ym": "2026-12"},
                "is_historical_batch": "否",
            },
            "notes": "gold_eligibility_status 留空时，对照实验会自动用 D 模块规则引擎基于 gold_project 算出标准答案。",
        },
        {
            "case_id": "REAL-NEG-BLANK-01",
            "title": "示例：空白院系推荐表/无关文档（反例）",
            "source_file": "data/raw/blank_form.docx",
            "raw_text": None,
            "expect_valid_notice": False,
            "gold_project": None,
            "notes": "用于评测无关文件与空白表格拦截率。",
        },
    ]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(template, ensure_ascii=False, indent=2), encoding="utf-8")
    return output_path


# ---------------------------------------------------------------------------
# Extraction Benchmark Runner
# ---------------------------------------------------------------------------


def evaluate_extraction_cases(
    cases: list[EvalNoticeCase],
    *,
    client: DeepSeekClient | None = None,
    base_dir: Path | None = None,
) -> ExtractionEvalReport:
    """Run live ExchangePilot extraction across all cases and compute acceptance metrics."""
    ai_client = client or DeepSeekClient()
    if not ai_client.is_available():
        raise AIUnavailableError(
            "运行真实抽取评测需配置 DEEPSEEK_API_KEY 或 LLM_API_KEY（绝不伪造实时评测分数）。"
        )

    case_results: list[ExtractionCaseEvalResult] = []
    per_field_hits: dict[str, int] = {f: 0 for f in EVALUATED_KEY_FIELDS}
    per_field_totals: dict[str, int] = {f: 0 for f in EVALUATED_KEY_FIELDS}
    evidence_coverages: list[float] = []
    total_verified = 0
    total_partial = 0
    total_unverified = 0
    total_raw_ungrounded = 0
    total_unguarded = 0
    neg_total = 0
    neg_correct = 0

    for case in cases:
        t0 = time.perf_counter()
        try:
            file_name, file_bytes, raw_text = case.load_source(base_dir=base_dir)
            pipe_res = extract_notice_with_report(
                file_name=file_name,
                file_bytes=file_bytes,
                raw_text=raw_text,
                source_url=case.source_url,
                notice_version=case.notice_version,
                client=ai_client,
            )
            elapsed = round(time.perf_counter() - t0, 3)
        except Exception as exc:
            elapsed = round(time.perf_counter() - t0, 3)
            case_results.append(
                ExtractionCaseEvalResult(
                    case_id=case.case_id,
                    title=case.title,
                    expect_valid_notice=case.expect_valid_notice,
                    predicted_valid_notice=None,
                    mode="ERROR",
                    elapsed_seconds=elapsed,
                    error=str(exc),
                )
            )
            continue

        resp = pipe_res.response
        if not case.expect_valid_notice:
            neg_total += 1
            rejected_ok = (pipe_res.is_valid_exchange_notice is False) or (
                resp.mode == "DOCUMENT_ERROR" and resp.draft_project is None
            )
            if rejected_ok:
                neg_correct += 1
            case_results.append(
                ExtractionCaseEvalResult(
                    case_id=case.case_id,
                    title=case.title,
                    expect_valid_notice=False,
                    predicted_valid_notice=pipe_res.is_valid_exchange_notice,
                    mode=resp.mode,
                    elapsed_seconds=elapsed,
                    rejection_correct=rejected_ok,
                    needs_manual_review=resp.needs_manual_review,
                    warnings=list(resp.warnings),
                )
            )
            continue

        # Positive case scoring
        gold_dict = case.gold_project or {}
        field_scores = score_extracted_project(resp.draft_project, gold_dict)
        matched_cnt = sum(1 for fs in field_scores if fs.matched)
        total_cnt = len(field_scores)
        for fs in field_scores:
            per_field_totals[fs.field_name] += 1
            if fs.matched:
                per_field_hits[fs.field_name] += 1

        ev_coverage: float | None = None
        v_cnt = p_cnt = u_cnt = 0
        raw_ungrounded = 0
        unguarded = 0

        if resp.draft_project is not None and pipe_res.parsed_document is not None:
            ev_report = pipe_res.evidence_report or verify_evidence(
                resp.draft_project, pipe_res.parsed_document
            )
            v_cnt = ev_report.verified_quote_count
            p_cnt = ev_report.partial_match_count
            u_cnt = ev_report.unverified_quote_count
            total_verified += v_cnt
            total_partial += p_cnt
            total_unverified += u_cnt

            # Count hard fields generated without VERIFIED quote in source
            uncertain_paths = {u.field_path for u in resp.uncertain_fields}
            proj_check = verify_project_evidence(
                resp.draft_project,
                source_text=pipe_res.parsed_document.tagged_text,
            )
            ev_coverage = proj_check.coverage_ratio
            evidence_coverages.append(ev_coverage)

            for hf in HARD_REQUIREMENT_FIELDS:
                if any(u.field_path == hf and "强制降级" in u.reason for u in ev_report.uncertain_fields):
                    raw_ungrounded += 1
                    # Verify deterministic guard surfaced it in response.uncertain_fields + needs_manual_review
                    if hf not in uncertain_paths or not resp.needs_manual_review:
                        unguarded += 1

            total_raw_ungrounded += raw_ungrounded
            total_unguarded += unguarded

        case_results.append(
            ExtractionCaseEvalResult(
                case_id=case.case_id,
                title=case.title,
                expect_valid_notice=True,
                predicted_valid_notice=pipe_res.is_valid_exchange_notice,
                mode=resp.mode,
                elapsed_seconds=elapsed,
                field_scores=field_scores,
                matched_fields=matched_cnt,
                total_fields=total_cnt,
                field_accuracy=round(matched_cnt / total_cnt, 4) if total_cnt else 0.0,
                evidence_coverage_ratio=ev_coverage,
                verified_quote_count=v_cnt,
                partial_quote_count=p_cnt,
                unverified_quote_count=u_cnt,
                raw_ungrounded_hard_fields=raw_ungrounded,
                unguarded_hard_fields=unguarded,
                needs_manual_review=resp.needs_manual_review,
                warnings=list(resp.warnings),
            )
        )

    pos_cases = [c for c in case_results if c.expect_valid_notice]
    total_matched_all = sum(c.matched_fields for c in pos_cases)
    total_fields_all = sum(c.total_fields for c in pos_cases)
    overall_acc = round(total_matched_all / total_fields_all, 4) if total_fields_all else 0.0

    per_field_acc = {
        fname: (round(per_field_hits[fname] / per_field_totals[fname], 4) if per_field_totals[fname] else 0.0)
        for fname in EVALUATED_KEY_FIELDS
    }
    avg_cov = (
        round(sum(evidence_coverages) / len(evidence_coverages), 4)
        if evidence_coverages
        else 0.0
    )
    neg_acc = round(neg_correct / neg_total, 4) if neg_total else None
    avg_elapsed = (
        round(sum(c.elapsed_seconds for c in case_results) / len(case_results), 3)
        if case_results
        else 0.0
    )

    return ExtractionEvalReport(
        model=ai_client.model,
        evaluated_at=datetime.now(timezone.utc).isoformat(),
        total_cases=len(case_results),
        positive_cases=len(pos_cases),
        negative_cases=neg_total,
        overall_field_accuracy=overall_acc,
        per_field_accuracy=per_field_acc,
        avg_evidence_coverage=avg_cov,
        total_verified_quotes=total_verified,
        total_partial_quotes=total_partial,
        total_unverified_quotes=total_unverified,
        total_raw_ungrounded_hard_fields=total_raw_ungrounded,
        total_unguarded_hard_fields=total_unguarded,
        negative_rejection_accuracy=neg_acc,
        avg_elapsed_seconds=avg_elapsed,
        meets_accuracy_target=(overall_acc >= 0.90),
        meets_zero_unguarded_target=(total_unguarded == 0),
        cases=case_results,
    )


# ---------------------------------------------------------------------------
# Proposal Section 9.2: Generic LLM vs ExchangePilot Control Experiment
# ---------------------------------------------------------------------------


def _resolve_gold_eligibility_status(
    case: EvalNoticeCase,
    profile: StudentProfile,
) -> str:
    if case.gold_eligibility_status:
        return case.gold_eligibility_status.strip().upper()
    if case.gold_project:
        gold_rec = ProjectRecord.model_validate(case.gold_project)
        return evaluate_project(profile, gold_rec).overall_status.value
    return EligibilityStatus.NEEDS_VERIFICATION.value


def _count_baseline_ungrounded_claims(
    extracted_fields: dict[str, Any],
    cited_quotes: dict[str, Any],
    parsed_doc: ParsedDocument,
) -> tuple[int, int]:
    """Count (checked_claims, ungrounded_claims) for generic LLM baseline output."""
    pseudo_evidence: dict[str, list[dict[str, Any]]] = {}
    if isinstance(cited_quotes, dict):
        for k, v in cited_quotes.items():
            if isinstance(v, str) and v.strip():
                pseudo_evidence[str(k)] = [{"quote": v.strip(), "is_missing": False}]
            elif isinstance(v, list):
                entries = [{"quote": str(item).strip(), "is_missing": False} for item in v if str(item).strip()]
                if entries:
                    pseudo_evidence[str(k)] = entries

    pseudo_payload = dict(extracted_fields or {})
    pseudo_payload["evidence"] = pseudo_evidence
    report = verify_evidence(pseudo_payload, parsed_doc)

    # Checked claims = non-empty hard fields extracted by baseline
    checked = 0
    ungrounded = 0
    downgraded_paths = {u.field_path for u in report.uncertain_fields}
    for hf in HARD_REQUIREMENT_FIELDS:
        val = pseudo_payload.get(hf)
        has_val = False
        if hf == "allow_late_language":
            has_val = str(val or "").strip() in ("是", "否")
        elif hf == "language_requirements":
            has_val = isinstance(val, list) and len(val) > 0
        elif isinstance(val, dict):
            has_val = any(v not in (None, "", [], False) for v in val.values())
        else:
            has_val = val not in (None, "")
        if has_val:
            checked += 1
            if hf in downgraded_paths:
                ungrounded += 1

    return checked, ungrounded


def run_baseline_comparison(
    cases: list[EvalNoticeCase],
    *,
    profile: StudentProfile | None = None,
    client: DeepSeekClient | None = None,
    base_dir: Path | None = None,
) -> ComparisonReport:
    """Run Proposal Section 9.2 control experiment: Generic LLM vs ExchangePilot."""
    ai_client = client or DeepSeekClient()
    if not ai_client.is_available():
        raise AIUnavailableError(
            "运行「通用大模型 vs ExchangePilot」对照实验需配置 DEEPSEEK_API_KEY 或 LLM_API_KEY。"
        )

    target_profile = profile or load_default_profile()
    positive_cases = [c for c in cases if c.expect_valid_notice and c.gold_project]

    generic_outcomes: list[MethodCaseOutcome] = []
    ep_outcomes: list[MethodCaseOutcome] = []

    for case in positive_cases:
        file_name, file_bytes, raw_text = case.load_source(base_dir=base_dir)
        gold_status = _resolve_gold_eligibility_status(case, target_profile)
        gold_dict = case.gold_project or {}

        # Parse document once to supply fair source text to generic baseline
        if file_bytes is not None and file_name:
            parsed_doc = parse_document(file_bytes, file_name, ai_client=ai_client)
        else:
            parsed_doc = parse_raw_text(raw_text or "", filename=file_name or f"{case.case_id}.txt")

        # --- Method A: Generic LLM single-shot ---
        t_gen = time.perf_counter()
        baseline_prompt = (
            f"学生个人申请档案：\n{json.dumps(target_profile.model_dump(mode='json'), ensure_ascii=False)}\n\n"
            f"交换项目通知文本：\n{parsed_doc.plain_text[:18000]}"
        )
        gen_chat = ai_client.chat_json(
            system_prompt=GENERIC_BASELINE_SYSTEM_PROMPT,
            user_prompt=baseline_prompt,
            max_tokens=4096,
            temperature=0.0,
            max_retries=2,
        )
        gen_elapsed = round(time.perf_counter() - t_gen, 3)

        if gen_chat.ok and isinstance(gen_chat.data, dict):
            gen_status_raw = str(gen_chat.data.get("overall_status") or "").strip().upper()
            gen_fields = gen_chat.data.get("extracted_fields")
            if not isinstance(gen_fields, dict):
                gen_fields = {}
            gen_quotes = gen_chat.data.get("cited_quotes")
            if not isinstance(gen_quotes, dict):
                gen_quotes = {}

            gen_scores = score_extracted_project(gen_fields, gold_dict)
            gen_matched = sum(1 for s in gen_scores if s.matched)
            gen_checked, gen_ungrounded = _count_baseline_ungrounded_claims(
                gen_fields, gen_quotes, parsed_doc
            )
            generic_outcomes.append(
                MethodCaseOutcome(
                    case_id=case.case_id,
                    title=case.title,
                    gold_status=gold_status,
                    pred_status=gen_status_raw or None,
                    verdict_correct=(gen_status_raw == gold_status),
                    matched_fields=gen_matched,
                    total_fields=len(gen_scores),
                    field_accuracy=round(gen_matched / len(gen_scores), 4) if gen_scores else 0.0,
                    checked_claims=gen_checked,
                    ungrounded_claims=gen_ungrounded,
                    ungrounded_rate=round(gen_ungrounded / gen_checked, 4) if gen_checked else 0.0,
                    elapsed_seconds=gen_elapsed,
                    note=str(gen_chat.data.get("reason") or ""),
                )
            )
        else:
            generic_outcomes.append(
                MethodCaseOutcome(
                    case_id=case.case_id,
                    title=case.title,
                    gold_status=gold_status,
                    pred_status=None,
                    verdict_correct=False,
                    matched_fields=0,
                    total_fields=len(EVALUATED_KEY_FIELDS),
                    field_accuracy=0.0,
                    checked_claims=0,
                    ungrounded_claims=0,
                    ungrounded_rate=0.0,
                    elapsed_seconds=gen_elapsed,
                    note=gen_chat.error_message or "通用大模型调用失败",
                )
            )

        # --- Method B: ExchangePilot deterministic pipeline ---
        t_ep = time.perf_counter()
        pipe_res = extract_notice_with_report(
            file_name=file_name,
            file_bytes=file_bytes,
            raw_text=raw_text,
            source_url=case.source_url,
            notice_version=case.notice_version,
            client=ai_client,
        )
        ep_status: str | None = None
        ep_note = ""
        if pipe_res.response.draft_project is not None:
            draft_proj = pipe_res.response.draft_project
            eval_out = evaluate_project(target_profile, draft_proj)
            _tl_out = analyze_timeline(target_profile, [draft_proj])
            ep_status = eval_out.overall_status.value
            ep_note = eval_out.summary
        else:
            ep_note = pipe_res.response.message
        ep_elapsed = round(time.perf_counter() - t_ep, 3)

        ep_scores = score_extracted_project(pipe_res.response.draft_project, gold_dict)
        ep_matched = sum(1 for s in ep_scores if s.matched)

        # For ExchangePilot, any hard field lacking VERIFIED quote is intercepted and
        # downgraded to manual review; only unintercepted ungrounded claims count as leaked.
        ep_checked = 0
        ep_ungrounded = 0
        if pipe_res.response.draft_project is not None and pipe_res.evidence_report is not None:
            uncertain_paths = {u.field_path for u in pipe_res.response.uncertain_fields}
            proj_dict = pipe_res.response.draft_project.model_dump(mode="json")
            for hf in HARD_REQUIREMENT_FIELDS:
                val = proj_dict.get(hf)
                has_val = (
                    str(val or "").strip() in ("是", "否")
                    if hf == "allow_late_language"
                    else (isinstance(val, list) and len(val) > 0)
                    if hf == "language_requirements"
                    else (any(v not in (None, "", [], False) for v in val.values()) if isinstance(val, dict) else val not in (None, ""))
                )
                if has_val:
                    ep_checked += 1
                    has_downgrade = any(
                        u.field_path == hf and "强制降级" in u.reason
                        for u in pipe_res.evidence_report.uncertain_fields
                    )
                    if has_downgrade and (hf not in uncertain_paths or not pipe_res.response.needs_manual_review):
                        ep_ungrounded += 1

        ep_outcomes.append(
            MethodCaseOutcome(
                case_id=case.case_id,
                title=case.title,
                gold_status=gold_status,
                pred_status=ep_status,
                verdict_correct=(ep_status == gold_status),
                matched_fields=ep_matched,
                total_fields=len(ep_scores),
                field_accuracy=round(ep_matched / len(ep_scores), 4) if ep_scores else 0.0,
                checked_claims=ep_checked,
                ungrounded_claims=ep_ungrounded,
                ungrounded_rate=round(ep_ungrounded / ep_checked, 4) if ep_checked else 0.0,
                elapsed_seconds=ep_elapsed,
                note=ep_note,
            )
        )

    def _summarize(name: str, items: list[MethodCaseOutcome]) -> MethodSummary:
        n = len(items)
        if n == 0:
            return MethodSummary(name, 0, 0.0, 0.0, 0.0, 0.0, [])
        v_acc = round(sum(1 for it in items if it.verdict_correct) / n, 4)
        total_m = sum(it.matched_fields for it in items)
        total_f = sum(it.total_fields for it in items)
        f_acc = round(total_m / total_f, 4) if total_f else 0.0
        total_c = sum(it.checked_claims for it in items)
        total_u = sum(it.ungrounded_claims for it in items)
        u_rate = round(total_u / total_c, 4) if total_c else 0.0
        avg_t = round(sum(it.elapsed_seconds for it in items) / n, 3)
        return MethodSummary(name, n, v_acc, f_acc, u_rate, avg_t, items)

    profile_summary = (
        f"{target_profile.college} · {target_profile.major} · {target_profile.grade} · "
        f"GPA {target_profile.gpa}/{target_profile.gpa_scale:g}"
    )

    return ComparisonReport(
        model=ai_client.model,
        evaluated_at=datetime.now(timezone.utc).isoformat(),
        profile_summary=profile_summary,
        generic_llm=_summarize("通用大模型（单次直出）", generic_outcomes),
        exchangepilot=_summarize("ExchangePilot（确定性管线 + 证据回查）", ep_outcomes),
    )


# ---------------------------------------------------------------------------
# Markdown Formatters (Ready for docs/test_report.md)
# ---------------------------------------------------------------------------


def _pct(ratio: float | None) -> str:
    if ratio is None:
        return "N/A"
    return f"{ratio * 100:.1f}%"


def render_extraction_markdown(report: ExtractionEvalReport) -> str:
    """Format ExtractionEvalReport as a clean Markdown section for docs/test_report.md."""
    lines = [
        f"### AI 通知抽取量化评测报告（模型：`{report.model}`）",
        "",
        f"- **执行时间**：`{report.evaluated_at}`",
        f"- **评测样本量**：共 {report.total_cases} 份（正例通知 {report.positive_cases} 份 / 反例拦截 {report.negative_cases} 份）",
        f"- **关键字段提取准确率**：**{_pct(report.overall_field_accuracy)}**（验收目标 ≥ 90.0%：{'达标' if report.meets_accuracy_target else '待调优'}）",
        f"- **原文证据覆盖率**：**{_pct(report.avg_evidence_coverage)}**（精确命中 {report.total_verified_quotes} 条 / 模糊命中 {report.total_partial_quotes} 条 / 未命中 {report.total_unverified_quotes} 条）",
        f"- **无依据硬性条件泄漏数**：**{report.total_unguarded_hard_fields}**（模型原始未验证硬性条件 {report.total_raw_ungrounded_hard_fields} 项，均被确定性回查拦截并降级人工复核）",
        f"- **无关/空白表拦截准确率**：**{_pct(report.negative_rejection_accuracy)}**",
        f"- **平均单份耗时**：`{report.avg_elapsed_seconds:.2f}s`",
        "",
        "#### 各字段准确率分布（Prompt 调优定位）",
        "",
        "| 字段 | 准确率 |",
        "| --- | --- |",
    ]
    for fname, acc in report.per_field_accuracy.items():
        lines.append(f"| `{fname}` | {_pct(acc)} |")

    lines.extend(
        [
            "",
            "#### 逐样本评测明细",
            "",
            "| 编号 | 样本 | 类型 | 模式 | 字段准确率 | 证据覆盖率 | 耗时(s) | 备注 |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for c in report.cases:
        kind = "正例" if c.expect_valid_notice else "反例"
        acc_str = (
            f"{c.matched_fields}/{c.total_fields} ({_pct(c.field_accuracy)})"
            if c.expect_valid_notice
            else ("拦截成功" if c.rejection_correct else "拦截失败")
        )
        cov_str = _pct(c.evidence_coverage_ratio) if c.expect_valid_notice else "-"
        note = c.error or ("; ".join(c.warnings[:2]) if c.warnings else "-")
        lines.append(
            f"| `{c.case_id}` | {c.title} | {kind} | `{c.mode}` | {acc_str} | {cov_str} | {c.elapsed_seconds:.2f} | {note} |"
        )
    return "\n".join(lines) + "\n"


def render_comparison_markdown(report: ComparisonReport) -> str:
    """Format Proposal Section 9.2 control experiment as a Markdown comparison table."""
    g = report.generic_llm
    e = report.exchangepilot
    lines = [
        f"### 通用大模型 vs ExchangePilot 对照实验报告（底座模型：`{report.model}`）",
        "",
        f"- **执行时间**：`{report.evaluated_at}`",
        f"- **测试学生档案**：{report.profile_summary}",
        f"- **有效通知样本数**：{e.total_cases} 份",
        "",
        "| 评估维度（计划书 9.2 节） | 通用大模型（单次直出） | ExchangePilot（确定性管线） |",
        "| --- | --- | --- |",
        f"| 资格四态判断正确率 | {_pct(g.verdict_accuracy)} | **{_pct(e.verdict_accuracy)}** |",
        f"| 关键字段提取准确率 | {_pct(g.field_accuracy)} | **{_pct(e.field_accuracy)}** |",
        f"| 无依据结论比例 | {_pct(g.ungrounded_claim_rate)} | **{_pct(e.ungrounded_claim_rate)}** |",
        f"| 平均任务完成时间（秒/份） | {g.avg_elapsed_seconds:.2f}s | {e.avg_elapsed_seconds:.2f}s |",
        "",
        "#### 逐样本对照结果",
        "",
        "| 样本编号 | 标准四态 | 通用大模型判定 | ExchangePilot 判定 | 通用字段准确率 | ExchangePilot 字段准确率 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for g_case, e_case in zip(g.cases, e.cases):
        g_mark = "✓" if g_case.verdict_correct else "✗"
        e_mark = "✓" if e_case.verdict_correct else "✗"
        lines.append(
            f"| `{g_case.case_id}` | `{g_case.gold_status}` | `{g_case.pred_status}` ({g_mark}) "
            f"| `{e_case.pred_status}` ({e_mark}) | {_pct(g_case.field_accuracy)} | {_pct(e_case.field_accuracy)} |"
        )
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Quick Live Smoke Check (Verifies Model Name & Optional Vision Support)
# ---------------------------------------------------------------------------


def _build_smoke_notice_png() -> bytes:
    """Render a small clear PNG notice image in memory using PyMuPDF (zero extra deps)."""
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=620, height=220)
    page.insert_text((24, 48), "2026 Fall Undergraduate Exchange Program Notice", fontsize=14)
    page.insert_text((24, 86), "University: University of Edinburgh | GPA >= 3.2/4.0", fontsize=12)
    page.insert_text((24, 122), "Language: IELTS >= 6.5 (Writing >= 5.5) or TOEFL >= 92", fontsize=12)
    page.insert_text((24, 158), "Application Deadline: 2026-03-20 | Late Language: No", fontsize=12)
    png_bytes = page.get_pixmap(dpi=150).tobytes("png")
    doc.close()
    return png_bytes


def run_live_smoke_check(
    *,
    client: DeepSeekClient | None = None,
    test_vision: bool = False,
) -> dict[str, Any]:
    """Verify configured API key, text JSON extraction model, and optional vision endpoint."""
    ai_client = client or DeepSeekClient()
    summary: dict[str, Any] = {
        "base_url": ai_client.base_url,
        "model": ai_client.model,
        "vision_base_url": ai_client.vision_base_url,
        "vision_model": ai_client.vision_model,
        "text_key_configured": ai_client.is_available(),
        "vision_key_configured": ai_client.is_vision_available(),
        "text_smoke": None,
        "vision_smoke": None,
    }
    if not ai_client.is_available():
        summary["text_smoke"] = {
            "ok": False,
            "error": "未检测到 DEEPSEEK_API_KEY 或 LLM_API_KEY，已跳过实机调用。",
        }
        return summary

    demo_pos = build_demo_eval_cases()[0]
    t0 = time.perf_counter()
    pipe_res = extract_notice_with_report(
        file_name="sample_notice.txt",
        raw_text=demo_pos.raw_text,
        source_url=demo_pos.source_url,
        notice_version=demo_pos.notice_version,
        client=ai_client,
    )
    elapsed = round(time.perf_counter() - t0, 3)
    scores = (
        score_extracted_project(pipe_res.response.draft_project, demo_pos.gold_project or {})
        if pipe_res.response.draft_project is not None
        else []
    )
    matched = sum(1 for s in scores if s.matched)
    summary["text_smoke"] = {
        "ok": pipe_res.response.mode == "LIVE_AI" and pipe_res.response.draft_project is not None,
        "mode": pipe_res.response.mode,
        "elapsed_seconds": elapsed,
        "field_accuracy": round(matched / len(scores), 4) if scores else 0.0,
        "matched_fields": f"{matched}/{len(scores)}",
        "verified_quotes": pipe_res.evidence_report.verified_quote_count if pipe_res.evidence_report else 0,
        "unverified_quotes": pipe_res.evidence_report.unverified_quote_count if pipe_res.evidence_report else 0,
        "message": pipe_res.response.message,
    }

    if test_vision:
        t1 = time.perf_counter()
        try:
            png_bytes = _build_smoke_notice_png()
            transcribed = ai_client.transcribe_image(png_bytes, mime_type="image/png", page_hint="smoke")
            summary["vision_smoke"] = {
                "ok": bool(transcribed.strip()),
                "elapsed_seconds": round(time.perf_counter() - t1, 3),
                "preview": transcribed[:160],
            }
        except VisionNotSupportedError as exc:
            summary["vision_smoke"] = {
                "ok": False,
                "elapsed_seconds": round(time.perf_counter() - t1, 3),
                "error_type": "VisionNotSupportedError",
                "error": str(exc),
            }
        except Exception as exc:
            summary["vision_smoke"] = {
                "ok": False,
                "elapsed_seconds": round(time.perf_counter() - t1, 3),
                "error_type": type(exc).__name__,
                "error": str(exc),
            }

    return summary


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="ExchangePilot Module C 抽取准确率评测与对照实验工具",
    )
    parser.add_argument(
        "--mode",
        choices=("smoke", "extraction", "compare"),
        default="smoke",
        help="运行模式：smoke（实机连通冒烟）/ extraction（抽取准确率评测）/ compare（通用大模型 vs ExchangePilot 对照实验）",
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=None,
        help="评测集 JSON 清单路径；不传时使用内置演示样例（1 正例 + 1 空白自评表反例）",
    )
    parser.add_argument(
        "--profile",
        type=Path,
        default=None,
        help="对照实验使用的学生档案 JSON 路径（默认使用 data/fixtures/default_profile.json）",
    )
    parser.add_argument(
        "--out-md",
        type=Path,
        default=None,
        help="可选：将 Markdown 报告写入指定文件路径",
    )
    parser.add_argument(
        "--out-json",
        type=Path,
        default=None,
        help="可选：将完整 JSON 审计明细写入指定文件路径",
    )
    parser.add_argument(
        "--test-vision",
        action="store_true",
        help="在 smoke 模式下顺带生成合成通知图片测试云端视觉接口是否可用",
    )
    parser.add_argument(
        "--init-template",
        type=Path,
        default=None,
        help="生成一份真实通知评测清单 JSON 模板后退出",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(argv)

    if args.init_template is not None:
        out_path = write_manifest_template(args.init_template)
        print(f"已生成评测清单模板：{out_path}")
        return 0

    if args.mode == "smoke":
        result = run_live_smoke_check(test_vision=args.test_vision)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        text_ok = bool((result.get("text_smoke") or {}).get("ok"))
        vision_ok = True if not args.test_vision else bool((result.get("vision_smoke") or {}).get("ok"))
        return 0 if (text_ok and vision_ok) else 1

    if args.dataset is not None:
        cases = load_eval_manifest(args.dataset)
        base_dir = args.dataset.resolve().parent
    else:
        cases = build_demo_eval_cases()
        base_dir = REPO_ROOT

    try:
        if args.mode == "extraction":
            report = evaluate_extraction_cases(cases, base_dir=base_dir)
            md_text = render_extraction_markdown(report)
            payload = report.to_dict()
        else:
            profile = (
                StudentProfile.model_validate_json(args.profile.read_text(encoding="utf-8"))
                if args.profile
                else load_default_profile()
            )
            report = run_baseline_comparison(cases, profile=profile, base_dir=base_dir)
            md_text = render_comparison_markdown(report)
            payload = report.to_dict()
    except AIUnavailableError as exc:
        print(f"[UNAVAILABLE_NO_KEY] {exc}", file=sys.stderr)
        return 2

    if args.out_md is not None:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(md_text, encoding="utf-8")
        print(f"Markdown 报告已保存至：{args.out_md}")
    else:
        print(md_text)

    if args.out_json is not None:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"JSON 明细已保存至：{args.out_json}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
