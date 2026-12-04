"""Structured notice extraction pipeline with strict no-key degradation.

Principles:
- When use_cached_sample=True, explicitly return the pre-stored demo parse result
  clearly labeled as NOT live AI output.
- When no API Key is configured, NEVER fabricate live AI extraction results;
  return mode="UNAVAILABLE_NO_KEY" with a clear prompt to supply a key or load
  the explicitly labeled cached sample.
"""

from __future__ import annotations

import uuid

from backend.ai.client import LLMClient, LLMClientError, NoAPIKeyError
from backend.ai.document_parser import DocumentParseResult, parse_document_bytes, parse_raw_text
from backend.ai.evidence import verify_project_evidence
from backend.config import PROMPTS_DIR
from backend.database.seed import load_cached_sample_parse_result
from backend.schemas import (
    ParseNoticeResponse,
    ProjectRecord,
    RiskLevel,
    UncertainFieldItem,
    VerificationStatus,
)


def _load_extraction_prompt() -> str:
    prompt_path = PROMPTS_DIR / "extraction.txt"
    return prompt_path.read_text(encoding="utf-8")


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
) -> ParseNoticeResponse:
    """Parse uploaded file or raw text into a reviewable ProjectRecord draft."""
    if use_cached_sample:
        return load_cached_sample_parse_result()

    # Step 1: Deterministic document text extraction
    doc_result: DocumentParseResult
    if file_bytes is not None and file_name:
        doc_result = parse_document_bytes(file_name, file_bytes)
    elif raw_text is not None:
        doc_result = parse_raw_text(raw_text, file_name=file_name or "pasted_notice.txt")
    else:
        return ParseNoticeResponse(
            mode="DOCUMENT_ERROR",
            is_live_ai=False,
            is_cached_sample=False,
            source_label="输入缺失",
            message="请上传 PDF / Word / 文本文件、粘贴通知正文，或开启“加载预存样例解析结果”。",
            warnings=["未接收到文件或通知文本内容。"],
        )

    preview = doc_result.text[:280] + ("…" if len(doc_result.text) > 280 else "")

    if doc_result.is_scanned_or_empty or not doc_result.is_likely_relevant:
        return ParseNoticeResponse(
            mode="DOCUMENT_ERROR",
            is_live_ai=False,
            is_cached_sample=False,
            source_label="文档无法识别有效通知",
            message="未能从输入文件中识别出有效的国际交换项目通知，请检查是否为扫描件或无关文件。",
            file_name=doc_result.file_name,
            extracted_text_preview=preview or None,
            draft_project=None,
            warnings=doc_result.warnings,
        )

    # Step 2: Check API key availability BEFORE any AI call (strict no-fake rule)
    client = LLMClient(
        api_key=runtime_api_key,
        base_url=runtime_base_url,
        model=runtime_model,
    )
    if not client.is_available:
        return ParseNoticeResponse(
            mode="UNAVAILABLE_NO_KEY",
            is_live_ai=False,
            is_cached_sample=False,
            source_label="无 Key 降级提示（实时 AI 解析不可用）",
            message=(
                "当前处于「无 API Key 模式」，新通知实时 AI 结构化解析不可用（系统绝不伪造实时抽取结果）。"
                "您可在本地 .env 或右上角运行时设置中填入 API Key 后重试，或点击「加载预存样例解析结果」体验人工复核与会话比对闭环。"
            ),
            file_name=doc_result.file_name,
            extracted_text_preview=preview,
            draft_project=None,
            warnings=[
                "已完成本地文本提取，但因未配置 LLM_API_KEY 跳过大模型结构化抽取。",
                *doc_result.warnings,
            ],
        )

    # Step 3: Live AI extraction when API key is configured
    system_prompt = _load_extraction_prompt()
    user_payload = (
        f"文件名：{doc_result.file_name}\n"
        f"来源链接：{source_url or '用户本地上传'}\n"
        f"通知版本标识：{notice_version or '用户上传版本'}\n"
        f"--- 通知原文开始 ---\n{doc_result.text[:16000]}\n--- 通知原文结束 ---"
    )

    try:
        raw_json = client.chat_json(system_prompt=system_prompt, user_content=user_payload)
    except (NoAPIKeyError, LLMClientError) as exc:
        return ParseNoticeResponse(
            mode="UNAVAILABLE_NO_KEY",
            is_live_ai=False,
            is_cached_sample=False,
            source_label="实时 AI 服务异常",
            message=f"实时 AI 解析调用失败：{exc} 您仍可加载明确标注的预存样例解析结果继续演示。",
            file_name=doc_result.file_name,
            extracted_text_preview=preview,
            draft_project=None,
            warnings=[str(exc), *doc_result.warnings],
        )

    draft_dict = raw_json.get("draft_project") if isinstance(raw_json.get("draft_project"), dict) else raw_json
    draft_dict.setdefault("project_id", f"SESSION-UPLOAD-{uuid.uuid4().hex[:8].upper()}")
    draft_dict["verification_status"] = VerificationStatus.AI_PENDING_REVIEW.value
    draft_dict["is_session_only"] = True
    draft_dict["is_demo_fixture"] = False
    if source_url and not draft_dict.get("source_url"):
        draft_dict["source_url"] = source_url

    try:
        draft_project = ProjectRecord.model_validate(draft_dict)
    except Exception as exc:
        return ParseNoticeResponse(
            mode="DOCUMENT_ERROR",
            is_live_ai=True,
            is_cached_sample=False,
            source_label="实时 AI 输出结构校验失败",
            message=f"大模型返回字段未通过 Pydantic 数据契约校验（{exc}），已拦截不合规输出，请人工核对原文。",
            file_name=doc_result.file_name,
            extracted_text_preview=preview,
            draft_project=None,
            warnings=[str(exc), *doc_result.warnings],
        )

    # Step 4: Deterministic evidence verification on extracted output
    evidence_report = verify_project_evidence(draft_project, source_text=doc_result.text)
    uncertain_fields: list[UncertainFieldItem] = []

    raw_uncertain = raw_json.get("uncertain_fields")
    if isinstance(raw_uncertain, list):
        for entry in raw_uncertain:
            if isinstance(entry, dict) and entry.get("field_path"):
                uncertain_fields.append(
                    UncertainFieldItem(
                        field_path=str(entry["field_path"]),
                        reason=str(entry.get("reason") or "AI 标记为不确定项，请人工复核。"),
                        severity=RiskLevel.MEDIUM,
                    )
                )

    for ev_item in evidence_report.items:
        if ev_item.status in ("UNVERIFIED", "CONFLICT_PRESERVED"):
            uncertain_fields.append(
                UncertainFieldItem(
                    field_path=ev_item.field_path,
                    reason=ev_item.note,
                    severity=RiskLevel.HIGH,
                )
            )

    return ParseNoticeResponse(
        mode="LIVE_AI",
        is_live_ai=True,
        is_cached_sample=False,
        source_label=f"实时 AI 解析（模型：{client.model} · 待人工复核）",
        message="实时 AI 结构化抽取完成，请核对高亮的不确定项与原文摘录后再确认加入本次会话比对。",
        file_name=doc_result.file_name,
        extracted_text_preview=preview,
        draft_project=draft_project,
        uncertain_fields=uncertain_fields,
        warnings=doc_result.warnings,
    )
