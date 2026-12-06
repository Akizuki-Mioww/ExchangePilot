"""Structured exchange-notice extraction pipeline backed by DeepSeek JSON & Cloud Vision.

Fixed P0 deterministic pipeline:
1. document_parser: parse PDF/Word/Excel(.xlsx)/Image/text into location-tagged blocks
   (routing images & scanned PDFs to cloud vision when an API key is configured)
2. DeepSeekClient.chat_json: structured JSON extraction (strict no-key degradation)
3. Pydantic validation: strict contract enforcement against ProjectRecord
4. evidence.verify_evidence: pure-Python deterministic quote back-check & forced downgrade

Principles:
- When use_cached_sample=True, explicitly return the pre-stored fixture from data/fixtures/
  clearly labeled as NOT live AI output.
- When no API key is configured, NEVER fabricate live AI results; return UNAVAILABLE_NO_KEY.
- Extracted drafts are always marked is_session_only=True and verification_status="AI待复核",
  never written into the public SQLite project table.
- ``needs_manual_review`` and ``warnings`` from document_parser (e.g. image/scanned PDF
  vision transcriptions or large Excel summary sheets) are always forwarded to the final
  extraction output alongside deterministic evidence verification.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from backend.ai.client import AIUnavailableError, DeepSeekClient
from backend.ai.document_parser import (
    VISION_REVIEW_WARNING,
    ParsedDocument,
    parse_document,
    parse_raw_text,
)
from backend.ai.evidence import EvidenceCheckReport, verify_evidence
from backend.config import PROMPTS_DIR
from backend.database.seed import load_cached_sample_parse_result
from backend.schemas import (
    ApplicationStatus,
    ParseNoticeResponse,
    ProjectRecord,
    RiskLevel,
    TriState,
    UncertainFieldItem,
    VerificationStatus,
)

MAX_EXTRACTION_INPUT_CHARS = 18000

_SUBSCORE_KEY_ALIASES: dict[str, str] = {
    "listening": "listening",
    "听力": "listening",
    "reading": "reading",
    "阅读": "reading",
    "writing": "writing",
    "写作": "writing",
    "speaking": "speaking",
    "口语": "speaking",
}

_LANGUAGE_TYPE_ALIASES: dict[str, str] = {
    "ielts": "IELTS",
    "ielts academic": "IELTS",
    "ielts overall": "IELTS",
    "ielts academic（机考或线下）": "IELTS",
    "ielts academic(机考或线下)": "IELTS",
    "雅思": "IELTS",
    "雅思(学术类)": "IELTS",
    "雅思（学术类）": "IELTS",
    "雅思学术类": "IELTS",
    "学术类雅思": "IELTS",
    "toefl": "TOEFL",
    "toefl ibt": "TOEFL",
    "toefl cbt": "TOEFL CBT",
    "toefl pbt": "TOEFL PBT",
    "托福": "TOEFL",
    "托福ibt": "TOEFL",
    "托福 ibt": "TOEFL",
    "托福网考": "TOEFL",
    "新托福": "TOEFL",
    "toeic": "TOEIC",
    "cet-6": "CET-6",
    "cet6": "CET-6",
    "cet6级": "CET-6",
    "cet-6级": "CET-6",
    "六级": "CET-6",
    "英语六级": "CET-6",
    "大学英语六级": "CET-6",
    "大学英语六级考试": "CET-6",
    "英语六级考试": "CET-6",
    "cet-4": "CET-4",
    "cet4": "CET-4",
    "四级": "CET-4",
    "英语四级": "CET-4",
    "大学英语四级": "CET-4",
    "tem-4": "TEM-4",
    "tem4": "TEM-4",
    "tem4级": "TEM-4",
    "专四": "TEM-4",
    "专业四级": "TEM-4",
    "英语专业四级": "TEM-4",
    "tem-8": "TEM-8",
    "tem8": "TEM-8",
    "专八": "TEM-8",
    "英语专业八级": "TEM-8",
    "duolingo": "Duolingo",
    "duolingo english test": "Duolingo",
    "det": "Duolingo",
    "多邻国": "Duolingo",
    "多邻国英语测试": "Duolingo",
    "jlpt": "JLPT",
    "日语能力考": "JLPT",
    "日语能力考试": "JLPT",
    "日本语能力测试": "JLPT",
    "topik": "TOPIK",
    "韩语能力考": "TOPIK",
    "韩国语能力考试": "TOPIK",
    "pte": "PTE",
    "pte academic": "PTE",
}

_PROJECT_TYPE_ALIASES: dict[str, str] = {
    "校级": "校级",
    "校际": "校级",
    "校级项目": "校级",
    "校际项目": "校级",
    "学校级": "校级",
    "university": "校级",
    "university-level": "校级",
    "院级": "院级",
    "院际": "院级",
    "院级项目": "院级",
    "院际项目": "院级",
    "学院级": "院级",
    "college": "院级",
    "college-level": "院级",
}

_APPLICATION_STATUS_ALIASES: dict[str, str] = {
    "开放": "开放",
    "开放中": "开放",
    "报名中": "开放",
    "正在报名": "开放",
    "可申请": "开放",
    "open": "开放",
    "截止": "截止",
    "已截止": "截止",
    "已结束": "截止",
    "报名截止": "截止",
    "closed": "截止",
    "尚未开放": "尚未开放",
    "未开放": "尚未开放",
    "暂未开放": "尚未开放",
    "待开放": "尚未开放",
    "not_yet_open": "尚未开放",
    "状态待核实": "状态待核实",
    "待核实": "状态待核实",
    "未知": "状态待核实",
    "未提及": "状态待核实",
    "unknown": "状态待核实",
}

_TRISTATE_YES = {"是", "允许", "可以", "可补交", "yes", "true", "1"}
_TRISTATE_NO = {"否", "不允许", "不可", "不接受", "禁止", "no", "false", "0"}
_TRISTATE_UNKNOWN = {"未知", "未提及", "不确定", "待核实", "unknown", ""}

# Degree-level labels that are NOT specific undergraduate grades/cohorts
_NON_GRADE_DEGREE_TOKENS = {
    "本科",
    "本科生",
    "全日制本科生",
    "在读本科生",
    "全日制在读本科生",
    "研究生",
    "全日制研究生",
    "硕士",
    "硕士生",
    "硕士研究生",
    "博士",
    "博士生",
    "博士研究生",
    "本科生及研究生",
    "全日制本科生及研究生",
}

# Vague qualitative placeholders that must NOT masquerade as structured standardized exams
_QUALITATIVE_LANGUAGE_PLACEHOLDERS = {
    "其他",
    "其它",
    "other",
    "未知",
    "unknown",
    "未提及",
    "无",
    "none",
    "英语水平证书",
    "外语水平证明",
    "语言水平证明",
    "英语（听说读写）",
    "日语（听说读写）",
}

_SEVERITY_RANK: dict[RiskLevel, int] = {
    RiskLevel.HIGH: 3,
    RiskLevel.MEDIUM: 2,
    RiskLevel.LOW: 1,
    RiskLevel.UNKNOWN: 0,
}


class RawExtractionEnvelope(BaseModel):
    """Pydantic validator for the top-level JSON returned by DeepSeek extraction prompt."""

    is_valid_exchange_notice: bool = True
    rejection_reason: str | None = None
    draft_project: dict[str, Any] | None = None
    missing_fields: dict[str, str] = Field(default_factory=dict)
    uncertain_fields: list[dict[str, Any]] = Field(default_factory=list)


@dataclass
class ExtractionPipelineResult:
    """Detailed audit bundle returned by extract_notice_with_report()."""

    response: ParseNoticeResponse
    parsed_document: ParsedDocument | None = None
    evidence_report: EvidenceCheckReport | None = None
    is_valid_exchange_notice: bool | None = None
    rejection_reason: str | None = None
    needs_manual_review: bool = False


def _load_extraction_prompt() -> str:
    prompt_path = PROMPTS_DIR / "extraction.txt"
    return prompt_path.read_text(encoding="utf-8")


def _parse_risk_level(raw: Any) -> RiskLevel:
    if isinstance(raw, RiskLevel):
        return raw
    candidate = str(raw or "MEDIUM").strip().upper()
    try:
        return RiskLevel(candidate)
    except ValueError:
        return RiskLevel.MEDIUM


def _dedupe_warnings(items: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for item in items:
        cleaned = (item or "").strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


_YM_RE = re.compile(r"^(\d{4})-(\d{2})$")
_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_JLPT_LEVEL_EXTRACT_RE = re.compile(r"(?<![A-Za-z0-9])N\s*([1-5])(?![0-9])", re.IGNORECASE)
_TOPIK_LEVEL_EXTRACT_RE = re.compile(r"(?:TOPIK\s*[IⅠⅡ]*\s*)?([1-6])\s*(?:级|級)", re.IGNORECASE)
_TOPIK_DIGIT_RE = re.compile(r"^(?:level\s*|lv\.?\s*)?([1-6])$", re.IGNORECASE)


def _parse_strict_ym(raw: Any) -> str | None:
    """Validate and return canonical YYYY-MM (month 01..12), or None."""
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    m = _YM_RE.match(cleaned)
    if not m:
        return None
    month = int(m.group(2))
    if not (1 <= month <= 12):
        return None
    return cleaned


def _parse_strict_iso_date(raw: Any) -> date | None:
    """Validate and parse strict calendar YYYY-MM-DD, returning None for invalid/missing values."""
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if not _ISO_DATE_RE.match(cleaned):
        return None
    try:
        return date.fromisoformat(cleaned)
    except ValueError:
        return None


def reconcile_temporal_fields(
    normalized: dict[str, Any],
    *,
    reference_date: date | None = None,
) -> None:
    """Deterministically calibrate is_historical_batch and application_status from parsed dates.

    Design rules (eliminating LLM calendar drift on edge batches such as 2026F):
    - ``is_historical_batch``:
      1. If valid ``exchange_period.end_ym`` (YYYY-MM) is present: ``"是"`` iff ``end_ym < ref_ym``,
         else ``"否"``.
      2. Else if valid ``application_deadline`` (YYYY-MM-DD) is present:
         - ``app_dl >= ref`` (or valid ``start_ym >= ref_ym``) -> ``"否"``
         - ``(ref - app_dl).days >= 365`` -> ``"是"``
         - ``0 < (ref - app_dl).days < 365`` without explicit ``end_ym`` -> ``"未知"``
      3. Else (both date fields missing or conflict-nulled): preserve the model/original value
         (except when valid ``start_ym >= ref_ym``, which guarantees ``"否"``).
    - ``application_status``:
      1. If valid ``application_deadline`` (YYYY-MM-DD) is present:
         - ``app_dl < ref`` -> ``"截止"``
         - ``app_dl >= ref`` -> preserve ``"尚未开放"`` if explicitly set, otherwise ``"开放"``
      2. Else (missing or conflict-nulled): preserve the model/original value untouched.
    """
    ref = reference_date or date.today()
    ref_ym = ref.strftime("%Y-%m")

    raw_ep = normalized.get("exchange_period")
    start_ym = _parse_strict_ym(raw_ep.get("start_ym")) if isinstance(raw_ep, dict) else None
    end_ym = _parse_strict_ym(raw_ep.get("end_ym")) if isinstance(raw_ep, dict) else None
    app_dl = _parse_strict_iso_date(normalized.get("application_deadline"))

    # 1. Deterministic is_historical_batch calibration
    if end_ym is not None:
        normalized["is_historical_batch"] = "是" if end_ym < ref_ym else "否"
    elif app_dl is not None:
        if app_dl >= ref or (start_ym is not None and start_ym >= ref_ym):
            normalized["is_historical_batch"] = "否"
        elif (ref - app_dl).days >= 365:
            normalized["is_historical_batch"] = "是"
        else:
            # Edge window (< 1 year since deadline, missing exchange_period.end_ym): avoid LLM drift
            normalized["is_historical_batch"] = "未知"
    elif start_ym is not None and start_ym >= ref_ym:
        normalized["is_historical_batch"] = "否"

    # 2. Deterministic application_status calibration (only when explicit valid deadline exists)
    if app_dl is not None:
        if app_dl < ref:
            normalized["application_status"] = "截止"
        elif normalized.get("application_status") != "尚未开放":
            normalized["application_status"] = "开放"


def _normalize_min_level(test_type: str, raw_level: Any, raw_text: str | None = None) -> str | None:
    """Normalize JLPT (N1-N5) and TOPIK (1级-6级) level values deterministically."""
    tt_l = test_type.strip().lower()
    if "jlpt" in tt_l or "日语" in tt_l or "日本语" in tt_l:
        for src in (str(raw_level) if raw_level is not None else "", test_type, raw_text or ""):
            m = _JLPT_LEVEL_EXTRACT_RE.search(src)
            if m:
                return f"N{m.group(1)}"
        return None
    if "topik" in tt_l or "韩语" in tt_l or "韩国语" in tt_l:
        for idx, src in enumerate((str(raw_level) if raw_level is not None else "", test_type, raw_text or "")):
            m = _TOPIK_LEVEL_EXTRACT_RE.search(src)
            if m:
                return f"{m.group(1)}级"
            if idx == 0 and src.strip():
                b = _TOPIK_DIGIT_RE.match(src.strip())
                if b:
                    return f"{b.group(1)}级"
        return None
    if raw_level is None:
        return None
    cleaned = str(raw_level).strip()
    return cleaned or None


def _coerce_optional_float(raw: Any) -> tuple[float | None, bool]:
    """Parse float or numeric string safely. Returns (value, had_invalid_nonempty_input)."""
    if raw is None:
        return None, False
    if isinstance(raw, bool):
        return None, True
    if isinstance(raw, (int, float)):
        return float(raw), False
    text = str(raw).strip()
    if not text:
        return None, False
    try:
        return float(text), False
    except ValueError:
        return None, True


def _normalize_tristate(
    raw: Any,
    *,
    field_path: str,
    alerts: list[UncertainFieldItem],
) -> str:
    if isinstance(raw, bool):
        return "是" if raw else "否"
    if raw is None:
        return "未知"
    cleaned = str(raw).strip().lower()
    if cleaned in _TRISTATE_YES:
        return "是"
    if cleaned in _TRISTATE_NO:
        return "否"
    if cleaned in _TRISTATE_UNKNOWN:
        return "未知"
    alerts.append(
        UncertainFieldItem(
            field_path=field_path,
            reason=f"模型返回的三态值「{raw}」不符合契约枚举（是/否/未知），已保守置为「未知」，请人工核对。",
            severity=RiskLevel.MEDIUM,
        )
    )
    return "未知"


def _normalize_draft_dict(
    draft_dict: dict[str, Any],
    *,
    missing_fields: dict[str, str],
    source_url: str | None,
    notice_version: str | None,
    reference_date: date | None = None,
) -> tuple[dict[str, Any], list[UncertainFieldItem]]:
    """Normalize metadata, enums & numeric strings defensively without fabricating facts."""
    normalized = dict(draft_dict)
    alerts: list[UncertainFieldItem] = []

    if not normalized.get("project_id") or not str(normalized["project_id"]).strip():
        normalized["project_id"] = f"SESSION-UPLOAD-{uuid.uuid4().hex[:8].upper()}"

    if source_url and not normalized.get("source_url"):
        normalized["source_url"] = source_url

    # Required text metadata: preserve non-empty values; conservatively flag missing ones
    for req_field, cn_label in (
        ("university", "交换院校"),
        ("country_region", "国家/地区"),
        ("academic_term", "交换年度及学期"),
    ):
        val = normalized.get(req_field)
        if not isinstance(val, str) or not val.strip():
            normalized[req_field] = "待核实"
            alerts.append(
                UncertainFieldItem(
                    field_path=req_field,
                    reason=f"模型未提取到必填字段「{cn_label}」，已暂填「待核实」，请对照原文补全。",
                    severity=RiskLevel.HIGH,
                )
            )
        else:
            normalized[req_field] = val.strip()

    # Enum normalization: project_type
    raw_pt = normalized.get("project_type")
    pt_key = str(raw_pt or "").strip().lower()
    if pt_key in _PROJECT_TYPE_ALIASES:
        normalized["project_type"] = _PROJECT_TYPE_ALIASES[pt_key]
    else:
        normalized["project_type"] = "校级"
        alerts.append(
            UncertainFieldItem(
                field_path="project_type",
                reason=f"模型返回的项目层级「{raw_pt}」不符合契约枚举（校级/院级），已暂置为「校级」，请人工核对。",
                severity=RiskLevel.HIGH,
            )
        )

    # Enum normalization: application_status
    raw_status = normalized.get("application_status")
    status_key = str(raw_status or "").strip().lower()
    if status_key == "" or raw_status is None:
        normalized["application_status"] = "状态待核实"
    elif status_key in _APPLICATION_STATUS_ALIASES:
        normalized["application_status"] = _APPLICATION_STATUS_ALIASES[status_key]
    else:
        normalized["application_status"] = "状态待核实"
        alerts.append(
            UncertainFieldItem(
                field_path="application_status",
                reason=f"模型返回的申请状态「{raw_status}」不符合契约枚举，已保守置为「状态待核实」，请人工核对。",
                severity=RiskLevel.MEDIUM,
            )
        )

    # TriState normalization
    normalized["allow_late_language"] = _normalize_tristate(
        normalized.get("allow_late_language"),
        field_path="allow_late_language",
        alerts=alerts,
    )
    normalized["is_historical_batch"] = _normalize_tristate(
        normalized.get("is_historical_batch"),
        field_path="is_historical_batch",
        alerts=alerts,
    )

    # Deterministic calendar reconciliation for is_historical_batch & application_status
    reconcile_temporal_fields(normalized, reference_date=reference_date)

    # Normalize eligible_students lists defensively
    raw_elig = normalized.get("eligible_students")
    if isinstance(raw_elig, dict):
        elig_copy = dict(raw_elig)
        if elig_copy.get("all_colleges") is None:
            elig_copy["all_colleges"] = False
        for list_key in ("colleges", "majors", "grades"):
            lv = elig_copy.get(list_key)
            if lv is None:
                elig_copy[list_key] = []
            elif isinstance(lv, str):
                elig_copy[list_key] = [lv.strip()] if lv.strip() else []
        # Strip pure degree-level labels (e.g. "本科生", "研究生") from grades so they never
        # cause false NOT_APPLICABLE mismatches against StudentProfile.grade ("大二"/"大三").
        if isinstance(elig_copy.get("grades"), list):
            elig_copy["grades"] = [
                str(g).strip()
                for g in elig_copy["grades"]
                if str(g).strip() and str(g).strip() not in _NON_GRADE_DEGREE_TOKENS
            ]
        normalized["eligible_students"] = elig_copy

    # Normalize gpa_requirement numeric fields defensively
    raw_gpa = normalized.get("gpa_requirement")
    if isinstance(raw_gpa, dict):
        gpa_copy = dict(raw_gpa)
        min_gpa_val, min_gpa_bad = _coerce_optional_float(gpa_copy.get("min_gpa"))
        gpa_copy["min_gpa"] = min_gpa_val
        if min_gpa_bad:
            alerts.append(
                UncertainFieldItem(
                    field_path="gpa_requirement",
                    reason=f"模型返回的最低 GPA「{raw_gpa.get('min_gpa')}」无法解析为数值，已置空待人工核对。",
                    severity=RiskLevel.HIGH,
                )
            )
        scale_val, scale_bad = _coerce_optional_float(gpa_copy.get("scale"))
        gpa_copy["scale"] = scale_val
        if scale_bad:
            alerts.append(
                UncertainFieldItem(
                    field_path="gpa_requirement",
                    reason=f"模型返回的 GPA 分制「{raw_gpa.get('scale')}」无法解析为数值，已置空待人工核对。",
                    severity=RiskLevel.MEDIUM,
                )
            )
        normalized["gpa_requirement"] = gpa_copy

    # Normalize required_documents if returned as single string
    raw_docs = normalized.get("required_documents")
    if isinstance(raw_docs, str):
        normalized["required_documents"] = [raw_docs.strip()] if raw_docs.strip() else None

    # Merge top-level missing_fields into draft_project.missing_reasons
    merged_missing: dict[str, str] = {}
    existing_missing = normalized.get("missing_reasons")
    if isinstance(existing_missing, dict):
        for k, v in existing_missing.items():
            if k and v:
                merged_missing[str(k)] = str(v)
    for k, v in (missing_fields or {}).items():
        if k and v and str(k) not in merged_missing:
            merged_missing[str(k)] = str(v)
    normalized["missing_reasons"] = merged_missing

    # Normalize language test_type aliases, numeric scores & subscore keys
    raw_langs = normalized.get("language_requirements")
    if isinstance(raw_langs, list):
        cleaned_langs: list[Any] = []
        for opt in raw_langs:
            if not isinstance(opt, dict):
                cleaned_langs.append(opt)
                continue
            opt_copy = dict(opt)
            raw_tt = str(opt_copy.get("test_type") or "").strip()
            if raw_tt:
                canonical_tt = _LANGUAGE_TYPE_ALIASES.get(raw_tt.lower(), raw_tt)
                if canonical_tt == raw_tt:
                    # Handle level-embedded exam names such as "JLPT N2" or "TOPIK 5级"
                    if _JLPT_LEVEL_EXTRACT_RE.search(raw_tt) and ("jlpt" in raw_tt.lower() or "日语" in raw_tt):
                        canonical_tt = "JLPT"
                    elif _TOPIK_LEVEL_EXTRACT_RE.search(raw_tt) and ("topik" in raw_tt.lower() or "韩语" in raw_tt or "韩国语" in raw_tt):
                        canonical_tt = "TOPIK"
                opt_copy["test_type"] = canonical_tt
            else:
                opt_copy["test_type"] = "OTHER"
                alerts.append(
                    UncertainFieldItem(
                        field_path="language_requirements",
                        reason="某条外语要求缺少考试类型名称，已暂标为 OTHER，请人工核对。",
                        severity=RiskLevel.MEDIUM,
                    )
                )

            norm_lvl = _normalize_min_level(
                raw_tt or opt_copy["test_type"],
                opt_copy.get("min_level"),
                opt_copy.get("raw_text") if isinstance(opt_copy.get("raw_text"), str) else None,
            )
            if norm_lvl is not None:
                opt_copy["min_level"] = norm_lvl

            total_val, total_bad = _coerce_optional_float(opt_copy.get("min_total"))
            opt_copy["min_total"] = total_val
            if total_bad:
                alerts.append(
                    UncertainFieldItem(
                        field_path="language_requirements",
                        reason=f"外语「{opt_copy['test_type']}」总分「{opt.get('min_total')}」无法解析为数值，已置空待核对。",
                        severity=RiskLevel.HIGH,
                    )
                )

            raw_subs = opt_copy.get("min_subscores")
            if isinstance(raw_subs, dict):
                mapped_subs: dict[str, float] = {}
                for sk, sv in raw_subs.items():
                    if sv is None:
                        continue
                    canonical_key = _SUBSCORE_KEY_ALIASES.get(str(sk).strip().lower(), str(sk).strip())
                    sub_val, sub_bad = _coerce_optional_float(sv)
                    if sub_val is not None:
                        mapped_subs[canonical_key] = sub_val
                    elif sub_bad:
                        alerts.append(
                            UncertainFieldItem(
                                field_path=f"language_requirements.{opt_copy['test_type'].lower()}.{canonical_key}",
                                reason=f"外语单项分「{sk}={sv}」无法解析为数值，已忽略，请人工核对。",
                                severity=RiskLevel.MEDIUM,
                            )
                        )
                opt_copy["min_subscores"] = mapped_subs
            elif raw_subs is None:
                opt_copy["min_subscores"] = {}

            # Drop scoreless vague placeholder entries (e.g. "其他"/"未知"/"英语水平证书" with no score/level)
            # so qualitative prose does not trigger false NOT_ELIGIBLE in the deterministic rule engine.
            if (
                opt_copy.get("min_total") is None
                and not opt_copy.get("min_level")
                and not opt_copy.get("min_subscores")
                and str(opt_copy.get("test_type") or "").strip().lower() in _QUALITATIVE_LANGUAGE_PLACEHOLDERS
                and raw_tt  # Keep empty-test_type alert behavior for malformed exam entries
            ):
                continue

            cleaned_langs.append(opt_copy)
        if cleaned_langs:
            normalized["language_requirements"] = cleaned_langs
        elif raw_langs:
            normalized["language_requirements"] = None
            normalized["missing_reasons"].setdefault(
                "language_requirements",
                "原文仅提及定性外语要求，未明确具体标准化考试类型与最低分数线。",
            )
        else:
            normalized["language_requirements"] = cleaned_langs

    # Normalize evidence shape (ensure list[dict] and propagate caller source_url / notice_version)
    raw_evidence = normalized.get("evidence")
    if isinstance(raw_evidence, dict):
        cleaned_evidence: dict[str, list[dict[str, Any]]] = {}
        for field_path, ev_entries in raw_evidence.items():
            entries = [ev_entries] if isinstance(ev_entries, dict) else ev_entries
            if not isinstance(entries, list):
                continue
            cleaned_list: list[dict[str, Any]] = []
            for item in entries:
                if not isinstance(item, dict):
                    continue
                item_copy = dict(item)
                if source_url and not item_copy.get("source_url"):
                    item_copy["source_url"] = source_url
                if notice_version and not item_copy.get("notice_version"):
                    item_copy["notice_version"] = notice_version
                cleaned_list.append(item_copy)
            if cleaned_list:
                cleaned_evidence[str(field_path)] = cleaned_list
        normalized["evidence"] = cleaned_evidence
    elif raw_evidence is None:
        normalized["evidence"] = {}

    # Always enforce session isolation and AI-pending-review provenance
    normalized["verification_status"] = VerificationStatus.AI_PENDING_REVIEW.value
    normalized["verified_at"] = None
    normalized["is_session_only"] = True
    normalized["is_demo_fixture"] = False

    return normalized, alerts


def _merge_uncertain_fields(
    llm_items: list[UncertainFieldItem],
    deterministic_items: list[UncertainFieldItem],
) -> list[UncertainFieldItem]:
    """Merge uncertain field alerts while keeping deterministic HIGH-risk alerts prioritized."""
    merged: list[UncertainFieldItem] = []
    seen: dict[tuple[str, str], int] = {}

    for item in [*deterministic_items, *llm_items]:
        key = (item.field_path, item.reason)
        if key in seen:
            idx = seen[key]
            if _SEVERITY_RANK[item.severity] > _SEVERITY_RANK[merged[idx].severity]:
                merged[idx] = item
            continue
        seen[key] = len(merged)
        merged.append(item)

    merged.sort(key=lambda it: -_SEVERITY_RANK.get(it.severity, 0))
    return merged


def extract_notice_with_report(
    *,
    file_name: str | None = None,
    file_bytes: bytes | None = None,
    raw_text: str | None = None,
    source_url: str | None = None,
    notice_version: str | None = None,
    use_cached_sample: bool = False,
    runtime_api_key: str | None = None,
    runtime_base_url: str | None = None,
    runtime_model: str | None = None,
    reference_date: date | None = None,
    client: DeepSeekClient | None = None,
) -> ExtractionPipelineResult:
    """Run the full notice extraction pipeline and return response + audit metadata."""
    # Explicit cached sample switch (for no-key / offline demo)
    if use_cached_sample:
        sample_resp = load_cached_sample_parse_result()
        sample_resp.needs_manual_review = bool(sample_resp.uncertain_fields) or sample_resp.needs_manual_review
        return ExtractionPipelineResult(
            response=sample_resp,
            parsed_document=None,
            evidence_report=None,
            is_valid_exchange_notice=True,
            rejection_reason=None,
            needs_manual_review=sample_resp.needs_manual_review,
        )

    # Prepare AI client upfront so document_parser can use cloud vision for images / scanned PDFs
    ai_client = client or DeepSeekClient(
        api_key=runtime_api_key,
        base_url=runtime_base_url,
        model=runtime_model,
    )

    # Step 1: Deterministic (or cloud-vision-assisted) location-tagged document parsing
    doc_result: ParsedDocument
    if file_bytes is not None and file_name:
        doc_result = parse_document(file_bytes, file_name, ai_client=ai_client)
    elif raw_text is not None:
        doc_result = parse_raw_text(raw_text, filename=file_name or "pasted_notice.txt")
    else:
        return ExtractionPipelineResult(
            response=ParseNoticeResponse(
                mode="DOCUMENT_ERROR",
                is_live_ai=False,
                is_cached_sample=False,
                source_label="输入缺失",
                message="请上传 PDF / Word / Excel / 图片 / 文本文件、粘贴通知正文，或开启“加载预存样例解析结果”。",
                needs_manual_review=True,
                warnings=["未接收到文件或通知文本内容。"],
            ),
            parsed_document=None,
            evidence_report=None,
            is_valid_exchange_notice=False,
            rejection_reason="未提供输入文件或文本。",
            needs_manual_review=True,
        )

    preview = doc_result.tagged_text[:280] + ("…" if len(doc_result.tagged_text) > 280 else "")

    # Block documents from which NO usable text could be extracted
    if doc_result.is_scanned_or_empty or not doc_result.tagged_text.strip():
        if doc_result.vision_unavailable_no_key:
            return ExtractionPipelineResult(
                response=ParseNoticeResponse(
                    mode="UNAVAILABLE_NO_KEY",
                    is_live_ai=False,
                    is_cached_sample=False,
                    source_label="无 Key 降级提示（实时视觉识别不可用）",
                    message=(
                        doc_result.error_message
                        or "实时图片识别需配置支持视觉的 API Key，当前可使用预存样例或粘贴文本解析。"
                    ),
                    file_name=doc_result.filename,
                    extracted_text_preview=preview or None,
                    draft_project=None,
                    needs_manual_review=True,
                    warnings=_dedupe_warnings(list(doc_result.warnings)),
                ),
                parsed_document=doc_result,
                evidence_report=None,
                is_valid_exchange_notice=None,
                rejection_reason=doc_result.error_message,
                needs_manual_review=True,
            )

        return ExtractionPipelineResult(
            response=ParseNoticeResponse(
                mode="DOCUMENT_ERROR",
                is_live_ai=False,
                is_cached_sample=False,
                source_label="文档解析异常（需人工复核）",
                message=(
                    doc_result.error_message
                    or "未能从输入文档提取有效文本，请检查是否为扫描件、加密文件或不支持格式，并人工复核或粘贴文字。"
                ),
                file_name=doc_result.filename,
                extracted_text_preview=preview or None,
                draft_project=None,
                needs_manual_review=True,
                warnings=_dedupe_warnings(list(doc_result.warnings)),
            ),
            parsed_document=doc_result,
            evidence_report=None,
            is_valid_exchange_notice=False,
            rejection_reason=doc_result.error_message or "文档无法提取有效文本。",
            needs_manual_review=True,
        )

    # Step 2: Check DeepSeek API key availability before live structured extraction
    if not ai_client.is_available():
        if not doc_result.is_likely_relevant:
            return ExtractionPipelineResult(
                response=ParseNoticeResponse(
                    mode="DOCUMENT_ERROR",
                    is_live_ai=False,
                    is_cached_sample=False,
                    source_label="文档无法识别为交换通知",
                    message="未能从输入文本中识别出有效的高校国际交换项目通知特征，请检查是否上传了无关文件。",
                    file_name=doc_result.filename,
                    extracted_text_preview=preview or None,
                    draft_project=None,
                    needs_manual_review=True,
                    warnings=_dedupe_warnings(list(doc_result.warnings)),
                ),
                parsed_document=doc_result,
                evidence_report=None,
                is_valid_exchange_notice=False,
                rejection_reason="缺少常见国际交换项目通知关键词，疑似无关文档。",
                needs_manual_review=True,
            )

        return ExtractionPipelineResult(
            response=ParseNoticeResponse(
                mode="UNAVAILABLE_NO_KEY",
                is_live_ai=False,
                is_cached_sample=False,
                source_label="无 Key 降级提示（实时 AI 解析不可用）",
                message=(
                    "实时 AI 解析不可用，可使用预存样例（未配置 DEEPSEEK_API_KEY / LLM_API_KEY 或运行时 API Key，系统绝不伪造实时抽取结果）。"
                    "您可在本地 .env 或右上角运行时设置中填入 API Key 后重试，或点击「加载预存样例解析结果」体验人工复核闭环。"
                ),
                file_name=doc_result.filename,
                extracted_text_preview=preview,
                draft_project=None,
                needs_manual_review=doc_result.needs_manual_review,
                warnings=_dedupe_warnings(
                    [
                        "已完成本地定位打标文本提取，但因未配置 DeepSeek API Key 跳过实时 AI 抽取。",
                        *doc_result.warnings,
                    ]
                ),
            ),
            parsed_document=doc_result,
            evidence_report=None,
            is_valid_exchange_notice=None,
            rejection_reason=None,
            needs_manual_review=True,
        )

    # Step 3: Live DeepSeek structured JSON extraction
    system_prompt = _load_extraction_prompt()
    total_tagged_len = len(doc_result.tagged_text)
    was_truncated = total_tagged_len > MAX_EXTRACTION_INPUT_CHARS
    truncation_warning = (
        f"原始文档共 {total_tagged_len} 字符，超过单次 AI 抽取长度上限（{MAX_EXTRACTION_INPUT_CHARS} 字符），"
        f"本次仅抽取前 {MAX_EXTRACTION_INPUT_CHARS} 字符；后半部分条款或附件表格可能未覆盖，请拆分上传或人工复核。"
        if was_truncated
        else None
    )

    ref_date = reference_date or date.today()
    user_payload = (
        f"当前系统日期：{ref_date.isoformat()}\n"
        f"文件名：{doc_result.filename}\n"
        f"文档类型：{doc_result.doc_type}（有效字符数：{doc_result.char_count}"
        + ("，来源经视觉识别需人工复核" if doc_result.used_vision else "")
        + "）\n"
        f"来源链接：{source_url or '用户本地上传'}\n"
        f"通知版本标识：{notice_version or '用户上传版本'}\n"
        f"--- 带定位标记的通知原文开始 ---\n"
        f"{doc_result.tagged_text[:MAX_EXTRACTION_INPUT_CHARS]}\n"
        f"--- 带定位标记的通知原文结束 ---"
    )

    try:
        chat_result = ai_client.chat_json(
            system_prompt=system_prompt,
            user_prompt=user_payload,
            max_tokens=4096,
            temperature=0.0,
            max_retries=2,
        )
    except AIUnavailableError as exc:
        return ExtractionPipelineResult(
            response=ParseNoticeResponse(
                mode="UNAVAILABLE_NO_KEY",
                is_live_ai=False,
                is_cached_sample=False,
                source_label="无 Key 降级提示（实时 AI 解析不可用）",
                message=str(exc),
                file_name=doc_result.filename,
                extracted_text_preview=preview,
                draft_project=None,
                needs_manual_review=True,
                warnings=_dedupe_warnings([str(exc), *doc_result.warnings]),
            ),
            parsed_document=doc_result,
            evidence_report=None,
            is_valid_exchange_notice=None,
            rejection_reason=None,
            needs_manual_review=True,
        )

    if not chat_result.ok or not isinstance(chat_result.data, dict):
        err_msg = chat_result.error_message or "DeepSeek 接口未返回有效 JSON。"
        return ExtractionPipelineResult(
            response=ParseNoticeResponse(
                mode="DOCUMENT_ERROR",
                is_live_ai=True,
                is_cached_sample=False,
                source_label="实时 AI 解析失败（已安全拦截）",
                message=f"实时 AI 解析未能获得合法结构化结果：{err_msg} 您可重试、人工录入或加载预存样例。",
                file_name=doc_result.filename,
                extracted_text_preview=preview,
                draft_project=None,
                needs_manual_review=True,
                warnings=_dedupe_warnings([*chat_result.failure_reasons, *doc_result.warnings]),
            ),
            parsed_document=doc_result,
            evidence_report=None,
            is_valid_exchange_notice=None,
            rejection_reason=err_msg,
            needs_manual_review=True,
        )

    raw_json = chat_result.data

    if "is_valid_exchange_notice" in raw_json or "draft_project" in raw_json:
        try:
            envelope = RawExtractionEnvelope.model_validate(raw_json)
        except ValidationError as exc:
            return ExtractionPipelineResult(
                response=ParseNoticeResponse(
                    mode="DOCUMENT_ERROR",
                    is_live_ai=True,
                    is_cached_sample=False,
                    source_label="实时 AI 输出结构校验失败",
                    message=f"大模型返回顶层结构未通过 Pydantic 校验（{exc}），已拦截不合规输出。",
                    file_name=doc_result.filename,
                    extracted_text_preview=preview,
                    draft_project=None,
                    needs_manual_review=True,
                    warnings=_dedupe_warnings([str(exc), *doc_result.warnings]),
                ),
                parsed_document=doc_result,
                evidence_report=None,
                is_valid_exchange_notice=None,
                rejection_reason=str(exc),
                needs_manual_review=True,
            )
    else:
        envelope = RawExtractionEnvelope(
            is_valid_exchange_notice=True,
            rejection_reason=None,
            draft_project=raw_json,
        )

    # Reject irrelevant documents / blank application or self-evaluation forms
    if not envelope.is_valid_exchange_notice:
        reason = envelope.rejection_reason or "输入文档不属于高校国际交换项目通知，已拒绝结构化抽取。"
        return ExtractionPipelineResult(
            response=ParseNoticeResponse(
                mode="DOCUMENT_ERROR",
                is_live_ai=True,
                is_cached_sample=False,
                source_label="非国际交换项目通知（AI 识别拦截）",
                message=f"输入文档不是有效的高校国际交换项目通知：{reason}",
                file_name=doc_result.filename,
                extracted_text_preview=preview,
                draft_project=None,
                needs_manual_review=True,
                warnings=_dedupe_warnings([reason, *doc_result.warnings]),
            ),
            parsed_document=doc_result,
            evidence_report=None,
            is_valid_exchange_notice=False,
            rejection_reason=reason,
            needs_manual_review=True,
        )

    if not isinstance(envelope.draft_project, dict):
        return ExtractionPipelineResult(
            response=ParseNoticeResponse(
                mode="DOCUMENT_ERROR",
                is_live_ai=True,
                is_cached_sample=False,
                source_label="实时 AI 输出缺少项目对象",
                message="模型标记为有效通知但未返回 draft_project 对象，已拦截，请重试或人工录入。",
                file_name=doc_result.filename,
                extracted_text_preview=preview,
                draft_project=None,
                needs_manual_review=True,
                warnings=_dedupe_warnings(["draft_project 为空。", *doc_result.warnings]),
            ),
            parsed_document=doc_result,
            evidence_report=None,
            is_valid_exchange_notice=True,
            rejection_reason="draft_project 为空。",
            needs_manual_review=True,
        )

    normalized_draft, normalization_alerts = _normalize_draft_dict(
        envelope.draft_project,
        missing_fields=envelope.missing_fields,
        source_url=source_url,
        notice_version=notice_version,
        reference_date=ref_date,
    )

    # Step 4: Strict Pydantic schema validation against ProjectRecord
    try:
        draft_project = ProjectRecord.model_validate(normalized_draft)
    except ValidationError as exc:
        return ExtractionPipelineResult(
            response=ParseNoticeResponse(
                mode="DOCUMENT_ERROR",
                is_live_ai=True,
                is_cached_sample=False,
                source_label="实时 AI 输出结构校验失败",
                message=f"大模型返回字段未通过 ProjectRecord 数据契约校验（{exc}），已拦截不合规输出，请人工核对原文。",
                file_name=doc_result.filename,
                extracted_text_preview=preview,
                draft_project=None,
                needs_manual_review=True,
                warnings=_dedupe_warnings([str(exc), *doc_result.warnings]),
            ),
            parsed_document=doc_result,
            evidence_report=None,
            is_valid_exchange_notice=True,
            rejection_reason=str(exc),
            needs_manual_review=True,
        )

    pre_had_app_deadline = draft_project.application_deadline is not None
    pre_had_end_ym = bool(draft_project.exchange_period and draft_project.exchange_period.end_ym)

    # Step 5: Pure-Python deterministic anti-hallucination evidence back-check
    evidence_report = verify_evidence(draft_project, doc_result)

    # If anti-hallucination evidence check stripped a fabricated deadline / end_ym, reset derived temporal labels
    if pre_had_app_deadline and draft_project.application_deadline is None:
        draft_project.application_status = ApplicationStatus.NEEDS_VERIFICATION
    if (
        pre_had_end_ym
        and not (draft_project.exchange_period and draft_project.exchange_period.end_ym)
        and draft_project.application_deadline is None
    ):
        draft_project.is_historical_batch = TriState.UNKNOWN

    llm_uncertain: list[UncertainFieldItem] = []
    for entry in envelope.uncertain_fields:
        if isinstance(entry, dict) and entry.get("field_path"):
            llm_uncertain.append(
                UncertainFieldItem(
                    field_path=str(entry["field_path"]),
                    reason=str(entry.get("reason") or "AI 标记为不确定项，请人工复核。"),
                    severity=_parse_risk_level(entry.get("severity")),
                )
            )

    deterministic_uncertain = [*evidence_report.uncertain_fields, *normalization_alerts]
    if was_truncated and truncation_warning:
        deterministic_uncertain.insert(
            0,
            UncertainFieldItem(
                field_path="全文截断",
                reason=truncation_warning,
                severity=RiskLevel.HIGH,
            ),
        )
    if doc_result.used_vision or doc_result.needs_manual_review:
        deterministic_uncertain.insert(
            0,
            UncertainFieldItem(
                field_path="视觉识别来源" if doc_result.used_vision else "文档来源复核",
                reason=(
                    VISION_REVIEW_WARNING
                    if doc_result.used_vision
                    else "原始文档解析阶段已标记需人工复核，请逐项核对关键硬性条件。"
                ),
                severity=RiskLevel.HIGH,
            ),
        )

    merged_uncertain = _merge_uncertain_fields(llm_uncertain, deterministic_uncertain)

    final_needs_manual_review = (
        doc_result.needs_manual_review
        or evidence_report.needs_manual_review
        or was_truncated
        or bool(normalization_alerts)
    )
    warnings = list(doc_result.warnings)
    if truncation_warning:
        warnings.append(truncation_warning)
    if evidence_report.needs_manual_review:
        warnings.append(evidence_report.summary)
    if draft_project.conflict_note:
        warnings.append(f"条款冲突提示：{draft_project.conflict_note}")
    warnings = _dedupe_warnings(warnings)

    if doc_result.used_vision:
        source_label = f"实时 AI 解析（含视觉识别 · 必须人工复核 · {ai_client.model}）"
        message = (
            "已完成图片/扫描件视觉转写与结构化抽取，并执行原文证据回查。"
            "因来源经过视觉识别，请务必对照原图人工核对 GPA、语言小分及截止日期后再加入会话比对。"
        )
    elif final_needs_manual_review:
        source_label = f"实时 AI 解析（DeepSeek: {ai_client.model} · 待人工复核）"
        message = (
            "实时 AI 结构化抽取完成，确定性原文回查发现部分字段缺少精确原文支撑或存在冲突，"
            "已自动降级高亮，请务必人工复核后再加入会话比对。"
        )
    else:
        source_label = f"实时 AI 解析（DeepSeek: {ai_client.model} · 待人工复核）"
        message = (
            "实时 AI 结构化抽取完成，且已通过确定性原文证据回查；"
            "请核对高亮的不确定项与原文摘录后再确认加入本次会话比对。"
        )

    response = ParseNoticeResponse(
        mode="LIVE_AI",
        is_live_ai=True,
        is_cached_sample=False,
        source_label=source_label,
        message=message,
        file_name=doc_result.filename,
        extracted_text_preview=preview,
        draft_project=draft_project,
        needs_manual_review=final_needs_manual_review,
        uncertain_fields=merged_uncertain,
        warnings=warnings,
    )

    return ExtractionPipelineResult(
        response=response,
        parsed_document=doc_result,
        evidence_report=evidence_report,
        is_valid_exchange_notice=True,
        rejection_reason=None,
        needs_manual_review=final_needs_manual_review,
    )


def extract_notice(
    *,
    file_name: str | None = None,
    file_bytes: bytes | None = None,
    raw_text: str | None = None,
    source_url: str | None = None,
    notice_version: str | None = None,
    use_cached_sample: bool = False,
    runtime_api_key: str | None = None,
    runtime_base_url: str | None = None,
    runtime_model: str | None = None,
    reference_date: date | None = None,
    client: DeepSeekClient | None = None,
) -> ParseNoticeResponse:
    """Parse uploaded file or raw text into a reviewable ProjectRecord draft."""
    return extract_notice_with_report(
        file_name=file_name,
        file_bytes=file_bytes,
        raw_text=raw_text,
        source_url=source_url,
        notice_version=notice_version,
        use_cached_sample=use_cached_sample,
        runtime_api_key=runtime_api_key,
        runtime_base_url=runtime_base_url,
        runtime_model=runtime_model,
        reference_date=reference_date,
        client=client,
    ).response
