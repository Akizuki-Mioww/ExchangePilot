"""Deterministic pure-Python field-level evidence verification and anti-hallucination engine.

Never relies on LLMs to self-verify quotes. All quote matching uses deterministic
normalization + exact substring matching + high-threshold difflib.SequenceMatcher
windowed similarity verification, plus mandatory downgrade rules for ungrounded
hard-requirement fields.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Literal

from backend.ai.document_parser import ParsedDocument
from backend.schemas import (
    EvidenceItem,
    EvidenceVerificationItem,
    ProjectRecord,
    RiskLevel,
    TriState,
    UncertainFieldItem,
    VerifyEvidenceResponse,
)

FIELD_LABELS: dict[str, str] = {
    "eligible_students": "适用对象（学院/专业/年级）",
    "gpa_requirement": "GPA 要求与分制",
    "language_requirements": "外语成绩要求（总分/单项）",
    "application_deadline": "报名截止日期",
    "language_deadline": "语言成绩补交截止日期",
    "allow_late_language": "是否允许补交语言成绩",
    "exchange_period": "交换起止年月",
    "is_historical_batch": "历史批次标记",
    "required_documents": "申请材料清单",
}

# Hard-requirement fields subject to mandatory downgrade when non-empty without VERIFIED evidence
HARD_REQUIREMENT_FIELDS: tuple[str, ...] = (
    "eligible_students",
    "gpa_requirement",
    "language_requirements",
    "application_deadline",
    "allow_late_language",
    "language_deadline",
)

DEFAULT_SIMILARITY_THRESHOLD = 0.85

_LOCATION_TAG_RE = re.compile(
    r"\[(?:"
    r"(?:第\d+页-)?(?:正文第\d+段|附件?表\d+第\d+行|表\d+第\d+行)"
    r"|附件表:\s*[^\[\]]+?第\d+行"
    r"|图片-视觉识别原文"
    r"|扫描PDF第\d+页-视觉识别原文"
    r")\]\s*"
)
_NUMBER_TOKEN_RE = re.compile(r"\d+(?:\.\d+)?")

_PUNCT_TRANSLATION = str.maketrans(
    {
        "。": ".",
        "、": ",",
        "，": ",",
        "；": ";",
        "：": ":",
        "（": "(",
        "）": ")",
        "【": "[",
        "】": "]",
        "《": "<",
        "》": ">",
        "“": '"',
        "”": '"',
        "‘": "'",
        "’": "'",
        "！": "!",
        "？": "?",
        "—": "-",
        "–": "-",
        "－": "-",
        "～": "~",
        "·": ".",
        "／": "/",
        "｜": "|",
    }
)


QuoteMatchStatus = Literal["VERIFIED", "PARTIAL_MATCH", "UNVERIFIED", "MISSING_ANNOTATED"]


@dataclass
class QuoteVerificationRecord:
    """Deterministic back-check status for a single EvidenceItem quote."""

    field_path: str
    quote: str | None
    location: str | None
    status: QuoteMatchStatus
    similarity: float
    matched_snippet: str | None = None
    conflict_flag: bool = False
    note: str = ""


@dataclass
class EvidenceCheckReport:
    """Aggregate result of verify_evidence(extracted_data, parsed_document)."""

    records: list[QuoteVerificationRecord] = field(default_factory=list)
    field_statuses: dict[str, QuoteMatchStatus] = field(default_factory=dict)
    uncertain_fields: list[UncertainFieldItem] = field(default_factory=list)
    needs_manual_review: bool = False
    verified_quote_count: int = 0
    partial_match_count: int = 0
    unverified_quote_count: int = 0
    missing_annotated_count: int = 0
    summary: str = ""


def normalize_for_matching(text: str) -> str:
    """Normalize whitespace, Unicode NFKC width, Chinese/English punctuation, and case."""
    if not text:
        return ""
    nfkc = unicodedata.normalize("NFKC", text)
    mapped = nfkc.translate(_PUNCT_TRANSLATION).lower()
    return re.sub(r"\s+", "", mapped)


def _strip_location_tags(tagged_text: str) -> str:
    return _LOCATION_TAG_RE.sub("", tagged_text)


def _extract_numbers(normalized_text: str) -> list[str]:
    return _NUMBER_TOKEN_RE.findall(normalized_text)


def _numbers_consistent(norm_quote: str, matched_window: str) -> bool:
    """Ensure every numeric token in the quote actually exists in the matched source window."""
    quote_nums = _extract_numbers(norm_quote)
    if not quote_nums:
        return True
    window_nums = _extract_numbers(matched_window)
    window_counts: dict[str, int] = {}
    for num in window_nums:
        window_counts[num] = window_counts.get(num, 0) + 1
    for num in quote_nums:
        if window_counts.get(num, 0) <= 0:
            return False
        window_counts[num] -= 1
    return True


def _match_quote_against_source(
    quote: str,
    *,
    norm_tagged: str,
    norm_plain: str,
    norm_blocks: list[str],
    similarity_threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
) -> tuple[Literal["VERIFIED", "PARTIAL_MATCH", "UNVERIFIED"], float, str | None, str]:
    """Deterministically verify a single quote against normalized source document text."""
    cleaned_quote = _strip_location_tags(quote).strip()
    norm_quote = normalize_for_matching(cleaned_quote)
    if not norm_quote:
        return "UNVERIFIED", 0.0, None, "摘录内容为空，无法回查原文。"

    # 1. Exact substring match after normalization (highest confidence)
    if norm_quote in norm_plain or norm_quote in norm_tagged:
        return "VERIFIED", 1.0, cleaned_quote[:120], "原文精确命中（空白与全半角标点归一化后完全一致）。"

    # Prevent tiny 1-3 char strings from falsely fuzzy-matching unrelated words
    if len(norm_quote) < 4 or not norm_plain:
        return "UNVERIFIED", 0.0, None, "原文未找到对应摘录。"

    # 2. High-threshold fuzzy matching via difflib.SequenceMatcher over aligned windows
    best_ratio = 0.0
    best_window = ""

    # Candidate windows from SequenceMatcher anchor blocks against full normalized plain text
    matcher = difflib.SequenceMatcher(None, norm_quote, norm_plain, autojunk=False)
    q_len = len(norm_quote)
    src_len = len(norm_plain)
    seen_spans: set[tuple[int, int]] = set()

    for block in matcher.get_matching_blocks():
        if block.size < 2:
            continue
        base_start = max(0, block.b - block.a)
        slack = max(2, int(q_len * 0.15))
        candidate_spans = (
            (base_start, min(src_len, base_start + q_len)),
            (max(0, base_start - slack), min(src_len, base_start + q_len + slack)),
            (base_start, min(src_len, base_start + q_len + slack)),
            (max(0, base_start - slack), min(src_len, base_start + q_len)),
        )
        for start, end in candidate_spans:
            if end <= start or (start, end) in seen_spans:
                continue
            seen_spans.add((start, end))
            window = norm_plain[start:end]
            ratio = difflib.SequenceMatcher(None, norm_quote, window, autojunk=False).ratio()
            if ratio > best_ratio:
                best_ratio = ratio
                best_window = window

    # Also evaluate individual blocks and adjacent block pairs when lengths are comparable
    for idx, blk in enumerate(norm_blocks):
        if not blk:
            continue
        candidates = [blk]
        if idx + 1 < len(norm_blocks) and norm_blocks[idx + 1]:
            candidates.append(blk + norm_blocks[idx + 1])
        for cand in candidates:
            if len(cand) > q_len * 2.2:
                continue
            ratio = difflib.SequenceMatcher(None, norm_quote, cand, autojunk=False).ratio()
            if ratio > best_ratio:
                best_ratio = ratio
                best_window = cand

    rounded_ratio = round(best_ratio, 4)
    if best_ratio >= similarity_threshold:
        if not _numbers_consistent(norm_quote, best_window):
            return (
                "UNVERIFIED",
                rounded_ratio,
                best_window[:120] or None,
                f"文本相似度虽达 {rounded_ratio:.2f}，但关键数值与原文不一致，疑似编造或篡改门槛数值。",
            )
        return (
            "PARTIAL_MATCH",
            rounded_ratio,
            best_window[:120] or None,
            f"原文模糊命中（相似度 {rounded_ratio:.2f} >= {similarity_threshold:.2f}），建议人工核对原文细节。",
        )

    return (
        "UNVERIFIED",
        rounded_ratio,
        None,
        f"原文未找到匹配摘录（最高相似度 {rounded_ratio:.2f} < {similarity_threshold:.2f}），疑似模型编造。",
    )


def _extract_data_as_dict(extracted_data: ProjectRecord | dict[str, Any]) -> dict[str, Any]:
    if isinstance(extracted_data, ProjectRecord):
        return extracted_data.model_dump(mode="python")
    if isinstance(extracted_data, dict):
        if "draft_project" in extracted_data and "evidence" not in extracted_data:
            inner = extracted_data.get("draft_project")
            if isinstance(inner, ProjectRecord):
                return inner.model_dump(mode="python")
            if isinstance(inner, dict):
                return inner
        return extracted_data
    return {}


def _has_non_empty_hard_value(data: dict[str, Any], field_path: str) -> bool:
    value = data.get(field_path)
    if value is None:
        return False

    if field_path == "eligible_students":
        if isinstance(value, dict):
            return bool(
                value.get("all_colleges")
                or value.get("colleges")
                or value.get("majors")
                or value.get("grades")
                or (isinstance(value.get("raw_text"), str) and value["raw_text"].strip())
            )
        return bool(value)

    if field_path == "gpa_requirement":
        if isinstance(value, dict):
            return bool(
                value.get("min_gpa") is not None
                or (isinstance(value.get("raw_text"), str) and value["raw_text"].strip())
            )
        return bool(value)

    if field_path == "language_requirements":
        return isinstance(value, list) and len(value) > 0

    if field_path in ("application_deadline", "language_deadline"):
        return isinstance(value, str) and bool(value.strip())

    if field_path == "allow_late_language":
        if isinstance(value, TriState):
            return value in (TriState.YES, TriState.NO)
        return str(value).strip() in (TriState.YES.value, TriState.NO.value)

    return bool(value)


def _matching_records_for_field(
    records: list[QuoteVerificationRecord],
    field_path: str,
) -> list[QuoteVerificationRecord]:
    matched = [
        rec
        for rec in records
        if rec.field_path == field_path or rec.field_path.startswith(f"{field_path}.")
    ]
    # Language deadline is frequently cited inside allow_late_language evidence in university notices
    if field_path == "language_deadline" and not matched:
        matched = [
            rec
            for rec in records
            if rec.field_path == "allow_late_language"
            or rec.field_path.startswith("allow_late_language.")
        ]
    return matched


def _field_matches_key(key: str, field_path: str) -> bool:
    return key == field_path or key.startswith(f"{field_path}.")


def verify_evidence(
    extracted_data: ProjectRecord | dict[str, Any],
    parsed_document: ParsedDocument | str,
    *,
    similarity_threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
) -> EvidenceCheckReport:
    """Deterministically verify all extracted evidence quotes against parsed_document.tagged_text.

    1. Normalizes whitespace and Chinese/English full/half-width punctuation, then performs
       exact substring matching against ``parsed_document.tagged_text`` (and tag-stripped text).
    2. Falls back to windowed ``difflib.SequenceMatcher`` matching (>= ``similarity_threshold``)
       to classify quotes as ``VERIFIED``, ``PARTIAL_MATCH``, or ``UNVERIFIED``.
    3. Mandatory downgrade rule: any hard-requirement field (GPA, language requirements,
       eligible students, application deadline, allow_late_language, language_deadline) with a
       non-empty value but ZERO ``VERIFIED`` supporting quotes is automatically added to
       ``uncertain_fields`` with ``needs_manual_review = True``.
    """
    data = _extract_data_as_dict(extracted_data)

    if isinstance(parsed_document, ParsedDocument):
        tagged_text = parsed_document.tagged_text or ""
        plain_text = parsed_document.plain_text or _strip_location_tags(tagged_text)
        raw_blocks = [b.text for b in parsed_document.blocks]
    else:
        tagged_text = str(parsed_document or "")
        plain_text = _strip_location_tags(tagged_text)
        raw_blocks = [ln.strip() for ln in plain_text.splitlines() if ln.strip()]

    norm_tagged = normalize_for_matching(tagged_text)
    norm_plain = normalize_for_matching(plain_text)
    norm_blocks = [normalize_for_matching(b) for b in raw_blocks if b.strip()]

    raw_evidence = data.get("evidence")
    evidence_map: dict[str, Any] = raw_evidence if isinstance(raw_evidence, dict) else {}

    records: list[QuoteVerificationRecord] = []
    field_statuses: dict[str, QuoteMatchStatus] = {}
    verified_count = 0
    partial_count = 0
    unverified_count = 0
    missing_annotated_count = 0
    needs_manual_review = False
    uncertain_fields: list[UncertainFieldItem] = []
    recorded_uncertain_keys: set[tuple[str, str]] = set()

    def _add_uncertain(field_path: str, reason: str, severity: RiskLevel) -> None:
        nonlocal needs_manual_review
        key = (field_path, reason)
        if key not in recorded_uncertain_keys:
            recorded_uncertain_keys.add(key)
            uncertain_fields.append(
                UncertainFieldItem(
                    field_path=field_path,
                    reason=reason,
                    severity=severity,
                )
            )
        needs_manual_review = True

    for field_path, ev_entries in evidence_map.items():
        if isinstance(ev_entries, dict):
            entries_list = [ev_entries]
        elif isinstance(ev_entries, list):
            entries_list = ev_entries
        else:
            continue

        key_statuses: list[QuoteMatchStatus] = []
        has_conflict = False

        for raw_entry in entries_list:
            if isinstance(raw_entry, EvidenceItem):
                entry = raw_entry.model_dump(mode="python")
            elif isinstance(raw_entry, dict):
                entry = raw_entry
            else:
                continue

            quote = entry.get("quote")
            location = entry.get("location")
            is_missing = bool(entry.get("is_missing", False))
            missing_reason = entry.get("missing_reason")
            conflict_flag = bool(entry.get("conflict_flag", False))
            if conflict_flag:
                has_conflict = True

            if is_missing and (quote is None or not str(quote).strip()):
                missing_annotated_count += 1
                rec = QuoteVerificationRecord(
                    field_path=field_path,
                    quote=None,
                    location=str(location) if location else None,
                    status="MISSING_ANNOTATED",
                    similarity=0.0,
                    matched_snippet=None,
                    conflict_flag=conflict_flag,
                    note=f"已标注原文缺失：{missing_reason or '原文未提及'}",
                )
                records.append(rec)
                key_statuses.append("MISSING_ANNOTATED")
                continue

            quote_str = str(quote).strip() if quote is not None else ""
            if not quote_str:
                unverified_count += 1
                rec = QuoteVerificationRecord(
                    field_path=field_path,
                    quote=None,
                    location=str(location) if location else None,
                    status="UNVERIFIED",
                    similarity=0.0,
                    matched_snippet=None,
                    conflict_flag=conflict_flag,
                    note="证据条目缺少 quote 摘录且未标注 is_missing=true。",
                )
                records.append(rec)
                key_statuses.append("UNVERIFIED")
                continue

            status, similarity, snippet, note = _match_quote_against_source(
                quote_str,
                norm_tagged=norm_tagged,
                norm_plain=norm_plain,
                norm_blocks=norm_blocks,
                similarity_threshold=similarity_threshold,
            )
            if status == "VERIFIED":
                verified_count += 1
            elif status == "PARTIAL_MATCH":
                partial_count += 1
            else:
                unverified_count += 1

            rec = QuoteVerificationRecord(
                field_path=field_path,
                quote=quote_str,
                location=str(location) if location else None,
                status=status,
                similarity=similarity,
                matched_snippet=snippet,
                conflict_flag=conflict_flag,
                note=note,
            )
            records.append(rec)
            key_statuses.append(status)

        # Aggregate per-key status
        if "VERIFIED" in key_statuses:
            field_statuses[field_path] = "VERIFIED"
        elif "PARTIAL_MATCH" in key_statuses:
            field_statuses[field_path] = "PARTIAL_MATCH"
        elif "UNVERIFIED" in key_statuses:
            field_statuses[field_path] = "UNVERIFIED"
        elif "MISSING_ANNOTATED" in key_statuses:
            field_statuses[field_path] = "MISSING_ANNOTATED"

        if has_conflict:
            _add_uncertain(
                field_path,
                f"字段「{FIELD_LABELS.get(field_path, field_path)}」存在多条冲突条款证据（conflict_flag=true），已并列保留，请人工复核。",
                RiskLevel.HIGH,
            )

    # Mandatory downgrade rule for hard-requirement fields
    downgraded_hard_fields: set[str] = set()
    for hard_field in HARD_REQUIREMENT_FIELDS:
        if not _has_non_empty_hard_value(data, hard_field):
            continue

        matched_recs = _matching_records_for_field(records, hard_field)
        has_verified = any(rec.status == "VERIFIED" for rec in matched_recs)
        if has_verified:
            continue

        downgraded_hard_fields.add(hard_field)
        label = FIELD_LABELS.get(hard_field, hard_field)
        has_partial = any(rec.status == "PARTIAL_MATCH" for rec in matched_recs)
        has_unverified = any(rec.status == "UNVERIFIED" for rec in matched_recs)

        if has_unverified and not has_partial:
            reason = (
                f"硬性条件「{label}」存在非空提取值，但其原文摘录均未在源文档中命中（UNVERIFIED），"
                "疑似无依据生成，已强制降级为待人工复核，禁止直接采信。"
            )
        elif has_partial:
            reason = (
                f"硬性条件「{label}」存在非空提取值，但仅有模糊命中证据（PARTIAL_MATCH），"
                "缺乏精确原文命中（VERIFIED）支撑，已强制降级为待人工复核。"
            )
        else:
            reason = (
                f"硬性条件「{label}」存在非空提取值，但没有任何已验证原文摘录（VERIFIED）支撑，"
                "已强制降级为待人工复核，请核对原始通知。"
            )
        _add_uncertain(hard_field, reason, RiskLevel.HIGH)

    # Also surface non-hard fields whose quotes were PARTIAL_MATCH or UNVERIFIED
    for field_path, agg_status in field_statuses.items():
        if any(_field_matches_key(field_path, hf) for hf in downgraded_hard_fields):
            continue
        label = FIELD_LABELS.get(field_path, field_path)
        if agg_status == "UNVERIFIED":
            _add_uncertain(
                field_path,
                f"字段「{label}」的原文摘录未在源文档中命中（UNVERIFIED），请人工复核。",
                RiskLevel.HIGH,
            )
        elif agg_status == "PARTIAL_MATCH":
            _add_uncertain(
                field_path,
                f"字段「{label}」的原文摘录为模糊命中（PARTIAL_MATCH），请人工核对原文表述。",
                RiskLevel.MEDIUM,
            )

    summary = (
        f"原文证据回查完成：精确命中 {verified_count} 条、模糊命中 {partial_count} 条、"
        f"未命中 {unverified_count} 条、缺失标注 {missing_annotated_count} 条；"
        + (
            f"共标记 {len(uncertain_fields)} 项待人工复核。"
            if needs_manual_review
            else "所有非空硬性条件均具备原文精确命中证据支撑。"
        )
    )

    return EvidenceCheckReport(
        records=records,
        field_statuses=field_statuses,
        uncertain_fields=uncertain_fields,
        needs_manual_review=needs_manual_review,
        verified_quote_count=verified_count,
        partial_match_count=partial_count,
        unverified_quote_count=unverified_count,
        missing_annotated_count=missing_annotated_count,
        summary=summary,
    )


def _find_matching_evidences(project: ProjectRecord, field_path: str) -> list[EvidenceItem]:
    items: list[EvidenceItem] = []
    for key, ev_list in project.evidence.items():
        if key == field_path or key.startswith(f"{field_path}."):
            items.extend(ev_list)
    return items


def verify_project_evidence(
    project: ProjectRecord,
    *,
    required_fields: list[str] | None = None,
    source_text: str | None = None,
    similarity_threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
) -> VerifyEvidenceResponse:
    """Verify every required field has original evidence or explicit missing annotation.

    When ``source_text`` is provided, also performs deterministic quote-to-source matching
    using ``verify_evidence`` so fabricated quotes cannot pass as VERIFIED.
    """
    fields_to_check = required_fields or [
        "eligible_students",
        "gpa_requirement",
        "language_requirements",
        "application_deadline",
        "allow_late_language",
        "exchange_period",
    ]

    items: list[EvidenceVerificationItem] = []
    verified_count = 0
    missing_annotated_count = 0
    unverified_count = 0
    conflict_count = 0

    source_report: EvidenceCheckReport | None = None
    if source_text is not None:
        source_report = verify_evidence(
            project,
            source_text,
            similarity_threshold=similarity_threshold,
        )

    for field_path in fields_to_check:
        label = FIELD_LABELS.get(field_path, field_path)
        ev_list = _find_matching_evidences(project, field_path)
        non_empty_quotes = [e for e in ev_list if not e.is_missing and e.quote and e.quote.strip()]
        missing_ev = [e for e in ev_list if e.is_missing and e.missing_reason]
        explicit_missing_reason = project.missing_reasons.get(field_path)
        has_conflict = any(e.conflict_flag for e in ev_list)

        if has_conflict and non_empty_quotes:
            if source_report is not None:
                matched_recs = _matching_records_for_field(source_report.records, field_path)
                has_exact = any(r.status == "VERIFIED" for r in matched_recs)
                has_unverified = any(r.status == "UNVERIFIED" for r in matched_recs)
                has_partial = any(r.status == "PARTIAL_MATCH" for r in matched_recs)
                if not has_exact or has_unverified:
                    unverified_count += 1
                    if has_unverified:
                        note_detail = (
                            "冲突条款中存在未在源文档中命中的摘录（UNVERIFIED），疑似无依据生成，请人工核对。"
                        )
                    elif has_partial:
                        note_detail = (
                            "冲突条款的原文摘录仅为模糊命中（PARTIAL_MATCH），未达到精确原文命中，请人工复核。"
                        )
                    else:
                        note_detail = "冲突条款缺少可回查的原文命中证据，请人工核对。"
                    items.append(
                        EvidenceVerificationItem(
                            field_path=field_path,
                            label=label,
                            status="UNVERIFIED",
                            has_evidence=False,
                            has_missing_annotation=False,
                            evidence_count=len(non_empty_quotes),
                            note=note_detail,
                        )
                    )
                    continue

            conflict_count += 1
            verified_count += 1
            items.append(
                EvidenceVerificationItem(
                    field_path=field_path,
                    label=label,
                    status="CONFLICT_PRESERVED",
                    has_evidence=True,
                    has_missing_annotation=False,
                    evidence_count=len(non_empty_quotes),
                    note=f"已并列保留 {len(non_empty_quotes)} 条冲突/补充来源证据，未自动覆盖，请人工复核。",
                )
            )
            continue

        if non_empty_quotes:
            if source_report is not None:
                matched_recs = _matching_records_for_field(source_report.records, field_path)
                has_exact = any(r.status == "VERIFIED" for r in matched_recs)
                has_partial = any(r.status == "PARTIAL_MATCH" for r in matched_recs)
                if not has_exact:
                    unverified_count += 1
                    note_detail = (
                        "原文摘录仅为模糊命中（PARTIAL_MATCH），未达到精确原文命中，请人工复核。"
                        if has_partial
                        else "原文摘录未在源文档中命中（UNVERIFIED），疑似无依据生成，请人工核对。"
                    )
                    items.append(
                        EvidenceVerificationItem(
                            field_path=field_path,
                            label=label,
                            status="UNVERIFIED",
                            has_evidence=False,
                            has_missing_annotation=False,
                            evidence_count=len(non_empty_quotes),
                            note=note_detail,
                        )
                    )
                    continue

            verified_count += 1
            items.append(
                EvidenceVerificationItem(
                    field_path=field_path,
                    label=label,
                    status="VERIFIED",
                    has_evidence=True,
                    has_missing_annotation=False,
                    evidence_count=len(non_empty_quotes),
                    note=f"已关联 {len(non_empty_quotes)} 条原文摘录与定位证据。",
                )
            )
            continue

        if missing_ev or explicit_missing_reason:
            missing_annotated_count += 1
            reason_text = explicit_missing_reason or (missing_ev[0].missing_reason or "原文未提及")
            items.append(
                EvidenceVerificationItem(
                    field_path=field_path,
                    label=label,
                    status="MISSING_ANNOTATED",
                    has_evidence=False,
                    has_missing_annotation=True,
                    evidence_count=len(ev_list),
                    note=f"已明确标注缺失原因：{reason_text}",
                )
            )
            continue

        unverified_count += 1
        items.append(
            EvidenceVerificationItem(
                field_path=field_path,
                label=label,
                status="UNVERIFIED",
                has_evidence=False,
                has_missing_annotation=False,
                evidence_count=0,
                note="缺少原文证据摘录，也未标注缺失原因；在人工补全前不得视作已核实结论。",
            )
        )

    total_checked = len(fields_to_check)
    covered = verified_count + missing_annotated_count
    coverage_ratio = round(covered / total_checked, 4) if total_checked > 0 else 1.0
    passed = unverified_count == 0

    if passed:
        summary = (
            f"证据校验通过：共检查 {total_checked} 项关键字段，"
            f"{verified_count} 项具备原文证据，{missing_annotated_count} 项已明确标注缺失原因。"
        )
    else:
        summary = (
            f"证据校验未通过：共 {unverified_count}/{total_checked} 项关键字段既无可靠原文证据也无缺失标注，请补充核验。"
        )

    return VerifyEvidenceResponse(
        project_id=project.project_id,
        passed=passed,
        coverage_ratio=coverage_ratio,
        total_checked=total_checked,
        verified_count=verified_count,
        missing_annotated_count=missing_annotated_count,
        unverified_count=unverified_count,
        conflict_count=conflict_count,
        items=items,
        summary=summary,
    )
