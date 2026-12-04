"""Document text extraction skeleton using PyMuPDF (PDF) and python-docx (Word)."""

from __future__ import annotations

from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path

NOTICE_RELEVANCE_KEYWORDS = (
    "交换",
    "交流",
    "选拔",
    "GPA",
    "绩点",
    "雅思",
    "IELTS",
    "托福",
    "TOEFL",
    "截止",
    "本科生",
    "exchange",
    "university",
    "学期",
)


@dataclass
class DocumentParseResult:
    """Extracted plain text plus structural diagnostics from an uploaded document."""

    file_name: str
    file_type: str
    text: str
    page_count: int = 1
    is_scanned_or_empty: bool = False
    is_likely_relevant: bool = True
    warnings: list[str] = field(default_factory=list)


def _check_relevance(text: str) -> tuple[bool, list[str]]:
    warnings: list[str] = []
    stripped = text.strip()
    if len(stripped) < 20:
        return False, ["提取文本过短（不足 20 字），无法识别为有效的交换项目通知。"]

    lowered = stripped.lower()
    hits = sum(1 for kw in NOTICE_RELEVANCE_KEYWORDS if kw.lower() in lowered)
    if hits < 2:
        warnings.append(
            "上传文本缺少常见交换项目关键词（如“交换/选拔/GPA/雅思/截止/学期”），疑似无关文件，请人工复核。"
        )
        return False, warnings
    return True, warnings


def parse_raw_text(raw_text: str, *, file_name: str = "pasted_notice.txt") -> DocumentParseResult:
    """Validate and wrap plain text pasted by the user."""
    cleaned = raw_text.strip()
    if not cleaned:
        return DocumentParseResult(
            file_name=file_name,
            file_type="text",
            text="",
            page_count=0,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            warnings=["输入文本为空，请粘贴通知正文或上传 PDF / Word 文件。"],
        )
    relevant, warnings = _check_relevance(cleaned)
    return DocumentParseResult(
        file_name=file_name,
        file_type="text",
        text=cleaned,
        page_count=1,
        is_scanned_or_empty=False,
        is_likely_relevant=relevant,
        warnings=warnings,
    )


def parse_document_bytes(file_name: str, content: bytes) -> DocumentParseResult:
    """Extract text from PDF (.pdf), Word (.docx), or plain text (.txt/.md)."""
    suffix = Path(file_name).suffix.lower()

    if suffix == ".pdf":
        return _parse_pdf(file_name, content)
    if suffix == ".docx":
        return _parse_docx(file_name, content)
    if suffix in (".txt", ".md", ""):
        text = _decode_text_bytes(content)
        return parse_raw_text(text, file_name=file_name)

    return DocumentParseResult(
        file_name=file_name,
        file_type=suffix or "unknown",
        text="",
        page_count=0,
        is_scanned_or_empty=True,
        is_likely_relevant=False,
        warnings=[f"暂不支持的文件格式「{suffix}」，目前仅支持 PDF（.pdf）、Word（.docx）与纯文本（.txt）。"],
    )


def _decode_text_bytes(content: bytes) -> str:
    for encoding in ("utf-8", "utf-8-sig", "gb18030", "gbk"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", errors="ignore")


def _parse_pdf(file_name: str, content: bytes) -> DocumentParseResult:
    try:
        import pymupdf as pdf_lib
    except ImportError:
        try:
            import fitz as pdf_lib  # type: ignore[no-redef]
        except ImportError as exc:
            return DocumentParseResult(
                file_name=file_name,
                file_type="pdf",
                text="",
                page_count=0,
                is_scanned_or_empty=True,
                is_likely_relevant=False,
                warnings=[f"未安装 PyMuPDF（pymupdf），无法解析 PDF：{exc}"],
            )

    try:
        doc = pdf_lib.open(stream=content, filetype="pdf")
    except Exception:
        return DocumentParseResult(
            file_name=file_name,
            file_type="pdf",
            text="",
            page_count=0,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            warnings=["无法读取该 PDF 文件，文件可能损坏或受加密保护，请人工核对原文件。"],
        )

    pages: list[str] = []
    with doc:
        page_count = len(doc)
        for idx, page in enumerate(doc, start=1):
            page_text = (page.get_text("text") or "").strip()
            if page_text:
                pages.append(f"[第{idx}页]\n{page_text}")

    combined = "\n\n".join(pages).strip()
    if len(combined) < 20:
        return DocumentParseResult(
            file_name=file_name,
            file_type="pdf",
            text=combined,
            page_count=page_count,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            warnings=["该 PDF 提取出的文字极少，可能为扫描图片件或空白文档，P0 阶段不自动 OCR，请人工复核并手动录入。"],
        )

    relevant, warnings = _check_relevance(combined)
    return DocumentParseResult(
        file_name=file_name,
        file_type="pdf",
        text=combined,
        page_count=page_count,
        is_scanned_or_empty=False,
        is_likely_relevant=relevant,
        warnings=warnings,
    )


def _parse_docx(file_name: str, content: bytes) -> DocumentParseResult:
    try:
        from docx import Document
    except ImportError as exc:
        return DocumentParseResult(
            file_name=file_name,
            file_type="docx",
            text="",
            page_count=0,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            warnings=[f"未安装 python-docx，无法解析 Word 文档：{exc}"],
        )

    try:
        document = Document(BytesIO(content))
    except Exception:
        return DocumentParseResult(
            file_name=file_name,
            file_type="docx",
            text="",
            page_count=0,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            warnings=["无法读取该 Word（.docx）文件，请确认文件未损坏且非旧版 .doc 格式。"],
        )

    blocks: list[str] = []
    for para in document.paragraphs:
        text = para.text.strip()
        if text:
            blocks.append(text)
    for table_idx, table in enumerate(document.tables, start=1):
        for row_idx, row in enumerate(table.rows, start=1):
            cells = [c.text.strip().replace("\n", " ") for c in row.cells if c.text.strip()]
            if cells:
                blocks.append(f"[表{table_idx}第{row_idx}行] " + " | ".join(cells))

    combined = "\n".join(blocks).strip()
    if len(combined) < 20:
        return DocumentParseResult(
            file_name=file_name,
            file_type="docx",
            text=combined,
            page_count=1,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            warnings=["Word 文档内容为空或文字过少，无法识别为有效通知。"],
        )

    relevant, warnings = _check_relevance(combined)
    return DocumentParseResult(
        file_name=file_name,
        file_type="docx",
        text=combined,
        page_count=1,
        is_scanned_or_empty=False,
        is_likely_relevant=relevant,
        warnings=warnings,
    )
