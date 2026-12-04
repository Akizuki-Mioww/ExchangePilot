"""Notice parsing (parse_notice) and evidence verification (verify_evidence) routes."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, UploadFile

from backend.ai import extract_notice, verify_project_evidence
from backend.database import get_project_by_id
from backend.schemas import (
    ParseNoticeRequest,
    ParseNoticeResponse,
    ProjectRecord,
    VerifyEvidenceRequest,
    VerifyEvidenceResponse,
)

router = APIRouter(prefix="/api", tags=["parse-and-evidence"])

# Explicit upload suffix allowlist aligned with backend/ai/document_parser.py and frontend NoticeParserView
ALLOWED_UPLOAD_EXTENSIONS: tuple[str, ...] = (
    ".pdf",
    ".docx",
    ".xlsx",
    ".txt",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
)
_ALLOWED_UPLOAD_EXTENSION_SET: frozenset[str] = frozenset(ALLOWED_UPLOAD_EXTENSIONS)


def _to_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in ("true", "1", "yes", "on")


def _validate_upload_extension(file_name: str) -> ParseNoticeResponse | None:
    """Validate uploaded file suffix against ALLOWED_UPLOAD_EXTENSIONS."""
    suffix = Path(file_name).suffix.lower()
    if suffix in _ALLOWED_UPLOAD_EXTENSION_SET:
        return None

    if suffix == ".xls":
        warning = "暂不支持旧版 .xls 格式，请另存为 .xlsx 后重新上传"
        return ParseNoticeResponse(
            mode="DOCUMENT_ERROR",
            is_live_ai=False,
            is_cached_sample=False,
            source_label="不支持的文件格式（需转换格式）",
            message=warning,
            file_name=file_name,
            draft_project=None,
            needs_manual_review=True,
            warnings=[warning],
        )

    allowed_display = "、".join(ALLOWED_UPLOAD_EXTENSIONS)
    warning = f"暂不支持的文件格式「{suffix or '无后缀'}」，仅允许上传：{allowed_display}。"
    return ParseNoticeResponse(
        mode="DOCUMENT_ERROR",
        is_live_ai=False,
        is_cached_sample=False,
        source_label="不支持的文件格式",
        message=warning,
        file_name=file_name,
        draft_project=None,
        needs_manual_review=True,
        warnings=[warning],
    )


@router.post("/parse-notice", response_model=ParseNoticeResponse)
async def parse_notice(request: Request) -> ParseNoticeResponse:
    """Parse an uploaded PDF/Word/Excel/Image/text notice or load explicitly labeled cached sample.

    Supports both:
    - multipart/form-data (file upload + optional form fields)
    - application/json (ParseNoticeRequest)
    Allowed upload suffixes: .pdf, .docx, .xlsx, .txt, .png, .jpg, .jpeg, .webp.
    Runtime API key may be passed via body/form field or X-LLM-API-Key header
    and is never logged or persisted.
    """
    content_type = (request.headers.get("content-type") or "").lower()
    header_api_key = request.headers.get("x-llm-api-key")
    header_base_url = request.headers.get("x-llm-base-url")
    header_model = request.headers.get("x-llm-model")

    if "multipart/form-data" in content_type:
        form = await request.form()
        upload = form.get("file")
        use_cached_sample = _to_bool(form.get("use_cached_sample"))

        file_name: str | None = None
        file_bytes: bytes | None = None
        if isinstance(upload, UploadFile) or hasattr(upload, "read"):
            raw_filename = getattr(upload, "filename", None)
            file_bytes = await upload.read()
            if raw_filename and (file_bytes or not use_cached_sample):
                file_name = str(raw_filename)
                if not use_cached_sample:
                    rejection = _validate_upload_extension(file_name)
                    if rejection is not None:
                        return rejection
            if not file_bytes:
                file_bytes = None

        raw_text_val = form.get("raw_text")
        raw_text = str(raw_text_val) if raw_text_val is not None and str(raw_text_val).strip() else None
        source_url = str(form.get("source_url")) if form.get("source_url") else None
        notice_version = str(form.get("notice_version")) if form.get("notice_version") else None
        runtime_api_key = (
            str(form.get("runtime_api_key")) if form.get("runtime_api_key") else header_api_key
        )
        runtime_base_url = (
            str(form.get("runtime_base_url")) if form.get("runtime_base_url") else header_base_url
        )
        runtime_model = (
            str(form.get("runtime_model")) if form.get("runtime_model") else header_model
        )

        return extract_notice(
            file_name=file_name,
            file_bytes=file_bytes,
            raw_text=raw_text,
            source_url=source_url,
            notice_version=notice_version,
            use_cached_sample=use_cached_sample,
            runtime_api_key=runtime_api_key,
            runtime_base_url=runtime_base_url,
            runtime_model=runtime_model,
        )

    raw_body = await request.body()
    if raw_body:
        try:
            payload = ParseNoticeRequest.model_validate_json(raw_body)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"请求体校验失败：{exc}") from exc
    else:
        payload = ParseNoticeRequest()

    return extract_notice(
        raw_text=payload.raw_text,
        source_url=payload.source_url,
        notice_version=payload.notice_version,
        use_cached_sample=payload.use_cached_sample,
        runtime_api_key=payload.runtime_api_key or header_api_key,
        runtime_base_url=payload.runtime_base_url or header_base_url,
        runtime_model=payload.runtime_model or header_model,
    )


@router.post("/verify-evidence", response_model=VerifyEvidenceResponse)
def verify_evidence(payload: VerifyEvidenceRequest) -> VerifyEvidenceResponse:
    """Check whether key requirements have original quotes or explicit missing annotations."""
    target_project: ProjectRecord | None = None

    if payload.project is not None:
        try:
            target_project = ProjectRecord.model_validate(payload.project)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"待校验项目对象不符合数据契约：{exc}") from exc
    elif payload.project_id:
        target_project = get_project_by_id(payload.project_id)
        if target_project is None:
            raise HTTPException(status_code=404, detail=f"未找到项目记录：{payload.project_id}")
    else:
        raise HTTPException(status_code=400, detail="请提供 project_id 或 project 对象进行证据校验。")

    return verify_project_evidence(target_project, required_fields=payload.required_fields)
