"""AI document parsing, structured extraction, deterministic evidence verification, and planning."""

from backend.ai.agent import (
    AGENT_TOOL_SCHEMAS,
    DEFAULT_MAX_AGENT_STEPS,
    run_agent_chat,
)
from backend.ai.client import (
    AIClientError,
    AIUnavailableError,
    ChatJSONResult,
    ChatToolsResult,
    DeepSeekClient,
    LLMClient,
    LLMClientError,
    NoAPIKeyError,
    VisionNotSupportedError,
)
from backend.ai.document_parser import (
    IMAGE_MIME_TYPES,
    SUPPORTED_UPLOAD_EXTENSIONS,
    DocumentBlock,
    DocumentParseResult,
    ParsedDocument,
    parse_document,
    parse_document_bytes,
    parse_raw_text,
)
from backend.ai.evidence import (
    EvidenceCheckReport,
    QuoteVerificationRecord,
    normalize_for_matching,
    verify_evidence,
    verify_project_evidence,
)
from backend.ai.extractor import (
    MAX_EXTRACTION_INPUT_CHARS,
    ExtractionPipelineResult,
    RawExtractionEnvelope,
    extract_notice,
    extract_notice_with_report,
)
from backend.ai.planner import (
    PlannerOutput,
    build_personalized_combo_hints,
    generate_application_plan,
    generate_plan,
    matches_region_preference,
    sanitize_no_guarantee_claims,
)

__all__ = [
    "AGENT_TOOL_SCHEMAS",
    "AIClientError",
    "AIUnavailableError",
    "ChatJSONResult",
    "ChatToolsResult",
    "DEFAULT_MAX_AGENT_STEPS",
    "DeepSeekClient",
    "DocumentBlock",
    "DocumentParseResult",
    "EvidenceCheckReport",
    "ExtractionPipelineResult",
    "IMAGE_MIME_TYPES",
    "LLMClient",
    "LLMClientError",
    "MAX_EXTRACTION_INPUT_CHARS",
    "NoAPIKeyError",
    "ParsedDocument",
    "PlannerOutput",
    "QuoteVerificationRecord",
    "RawExtractionEnvelope",
    "SUPPORTED_UPLOAD_EXTENSIONS",
    "VisionNotSupportedError",
    "build_personalized_combo_hints",
    "extract_notice",
    "extract_notice_with_report",
    "generate_application_plan",
    "generate_plan",
    "matches_region_preference",
    "normalize_for_matching",
    "parse_document",
    "parse_document_bytes",
    "parse_raw_text",
    "run_agent_chat",
    "sanitize_no_guarantee_claims",
    "verify_evidence",
    "verify_project_evidence",
]
