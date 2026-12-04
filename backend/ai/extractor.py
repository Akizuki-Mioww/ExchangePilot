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

import uuid
from dataclasses import dataclass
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
    ParseNoticeResponse,
    ProjectRecord,
    RiskLevel,
    UncertainFieldItem,
    VerificationStatus,
)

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


def _normalize_draft_dict(
    draft_dict: dict[str, Any],
    *,
    missing_fields: dict[str, str],
    source_url: str | None,
    notice_version: str | None,
) -> dict[str, Any]:
    """Normalize metadata & subscore keys defensively without altering factual values."""
    normalized = dict(draft_dict)

    if not normalized.get("project_id") or not str(normalized["project_id"]).strip():
        normalized["project_id"] = f"SESSION-UPLOAD-{uuid.uuid4().hex[:8].upper()}"

    if source_url and not normalized.get("source_url"):
        normalized["source_url"] = source_url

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

    # Normalize language subscore keys (e.g. "Writing" / "写作" -> "writing")
    raw_langs = normalized.get("language_requirements")
    if isinstance(raw_langs, list):
        cleaned_langs: list[Any] = []
        for opt in raw_langs:
            if not isinstance(opt, dict):
                cleaned_langs.append(opt)
                continue
            opt_copy = dict(opt)
            raw_subs = opt_copy.get("min_subscores")
            if isinstance(raw_subs, dict):
                mapped_subs: dict[str, Any] = {}
                for sk, sv in raw_subs.items():
                    if sv is None:
                        continue
                    canonical_key = _SUBSCORE_KEY_ALIASES.get(str(sk).strip().lower(), str(sk).strip())
                    mapped_subs[canonical_key] = sv
                opt_copy["min_subscores"] = mapped_subs
            elif raw_subs is None:
                opt_copy["min_subscores"] = {}
            cleaned_langs.append(opt_copy)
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

    return normalized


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
                    "实时 AI 解析不可用，可使用预存样例（未配置 DEEPSEEK_API_KEY 或运行时 API Key，系统绝不伪造实时抽取结果）。"
                    "您可在本地 .env 或右上角运行时设置中填入 DeepSeek API Key 后重试，或点击「加载预存样例解析结果」体验人工复核闭环。"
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
    user_payload = (
        f"文件名：{doc_result.filename}\n"
        f"文档类型：{doc_result.doc_type}（有效字符数：{doc_result.char_count}"
        + ("，来源经视觉识别需人工复核" if doc_result.used_vision else "")
        + "）\n"
        f"来源链接：{source_url or '用户本地上传'}\n"
        f"通知版本标识：{notice_version or '用户上传版本'}\n"
        f"--- 带定位标记的通知原文开始 ---\n"
        f"{doc_result.tagged_text[:18000]}\n"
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

    normalized_draft = _normalize_draft_dict(
        envelope.draft_project,
        missing_fields=envelope.missing_fields,
        source_url=source_url,
        notice_version=notice_version,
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

    # Step 5: Pure-Python deterministic anti-hallucination evidence back-check
    evidence_report = verify_evidence(draft_project, doc_result)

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

    deterministic_uncertain = list(evidence_report.uncertain_fields)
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

    final_needs_manual_review = doc_result.needs_manual_review or evidence_report.needs_manual_review
    warnings = list(doc_result.warnings)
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
        client=client,
    ).response
