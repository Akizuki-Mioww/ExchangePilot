"""Source-traceable document parser for PDF, Word, Excel (.xlsx), images, and plain text.

Produces a unified ``ParsedDocument`` structure with traceable location tags such as:
- PDF:         ``[第1页-正文第2段]``, ``[第2页-表1第3行]``
- Scanned PDF: ``[扫描PDF第1页-视觉识别原文]``
- Word:        ``[正文第1段]``, ``[附件表1第2行]``
- Excel:       ``[附件表: Sheet1 第3行] 表头1: 值1 | 表头2: 值2``
- Image:       ``[图片-视觉识别原文]``
- Text:        ``[正文第1段]``

Lightweight by design: uses pure-Python ``openpyxl`` for Excel and cloud vision APIs
via ``DeepSeekClient.transcribe_image`` for images / scanned PDFs (NO PaddleOCR /
Tesseract / easyocr local OCR dependencies). Never raises uncaught exceptions on
corrupted, encrypted, empty, or unsupported files.
"""

from __future__ import annotations

import datetime as dt
import os
import re
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Any

from backend.ai.client import AIClientError, AIUnavailableError, VisionNotSupportedError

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
    "六级",
    "CET",
    "截止",
    "本科生",
    "exchange",
    "university",
    "学期",
    "院级",
    "校级",
    "派出",
)

IMAGE_MIME_TYPES: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

SUPPORTED_UPLOAD_EXTENSIONS: tuple[str, ...] = (
    ".pdf",
    ".docx",
    ".xlsx",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".txt",
    ".md",
)

SCANNED_PDF_MIN_TOTAL_CHARS = 50
SCANNED_PDF_MIN_AVG_CHARS_PER_PAGE = 20.0
EXCEL_LARGE_SHEET_ROW_THRESHOLD = 20
DEFAULT_VISION_MAX_PDF_PAGES = 5

SCANNED_PDF_WARNING = "疑似扫描件或加密 PDF，无法提取有效文本，请人工复核或粘贴文字"
VISION_REVIEW_WARNING = "内容来自图片视觉识别，请对照原图核对 GPA、语言小分及截止日期"
VISION_NO_KEY_WARNING = "实时图片识别需配置支持视觉的 API Key，当前可使用预存样例或粘贴文本解析"
LEGACY_XLS_WARNING = "暂不支持旧版 .xls 格式，请另存为 .xlsx 后重新上传"
EXCEL_MULTI_PROJECT_WARNING = "检测到包含多条项目的汇总表格，建议先筛选或拆分目标院校行后再精确核验"

_ASCII_WORD_CHAR_RE = re.compile(r"[A-Za-z0-9]")
_DATA_VALUE_HINT_RE = re.compile(
    r"(?:\d{4}[-/年.]\d{1,2}[-/月.]\d{1,2}|\b[2-4]\.\d{1,2}\b|\b[5-9]\.[05]\b|大学|学院|University|College)",
    flags=re.IGNORECASE,
)


@dataclass
class DocumentBlock:
    """Single traceable paragraph, table row, or vision-transcribed block."""

    location: str
    text: str
    block_type: str = "paragraph"  # "paragraph" | "table_row" | "excel_row" | "vision_image" | "vision_page"
    page: int | None = None
    table_index: int | None = None
    row_index: int | None = None
    sheet_name: str | None = None

    @property
    def tagged_line(self) -> str:
        return f"[{self.location}] {self.text}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "location": self.location,
            "text": self.text,
            "block_type": self.block_type,
            "page": self.page,
            "table_index": self.table_index,
            "row_index": self.row_index,
            "sheet_name": self.sheet_name,
        }


@dataclass
class ParsedDocument:
    """Unified parsed document payload consumed by extractor and evidence verifier."""

    filename: str
    doc_type: str  # "pdf" | "docx" | "xlsx" | "xls" | "image" | "text" | "unsupported"
    tagged_text: str
    blocks: list[DocumentBlock] = field(default_factory=list)
    char_count: int = 0
    page_count: int = 0
    warnings: list[str] = field(default_factory=list)
    needs_manual_review: bool = False
    is_scanned_or_empty: bool = False
    is_likely_relevant: bool = True
    used_vision: bool = False
    vision_unavailable_no_key: bool = False
    error_message: str | None = None

    @property
    def text(self) -> str:
        """Backward-compatible alias for tagged_text."""
        return self.tagged_text

    @property
    def plain_text(self) -> str:
        """All block contents concatenated without location tags."""
        return "\n".join(block.text for block in self.blocks)

    @property
    def file_name(self) -> str:
        """Backward-compatible alias for filename."""
        return self.filename

    @property
    def file_type(self) -> str:
        """Backward-compatible alias for doc_type."""
        return self.doc_type


# Backward-compatible type alias
DocumentParseResult = ParsedDocument


def _count_effective_chars(blocks: list[DocumentBlock]) -> int:
    return sum(len(re.sub(r"\s+", "", block.text)) for block in blocks)


def _get_vision_max_pdf_pages(ai_client: Any | None = None) -> int:
    attr_val = getattr(ai_client, "vision_max_pdf_pages", None)
    if isinstance(attr_val, int) and attr_val > 0:
        return attr_val
    raw = (os.getenv("VISION_MAX_PDF_PAGES") or "").strip()
    if raw:
        try:
            parsed = int(raw)
            if parsed > 0:
                return parsed
        except ValueError:
            pass
    return DEFAULT_VISION_MAX_PDF_PAGES


def _client_supports_vision(ai_client: Any | None) -> bool:
    if ai_client is None:
        return False
    if hasattr(ai_client, "is_vision_available") and callable(ai_client.is_vision_available):
        return bool(ai_client.is_vision_available())
    if hasattr(ai_client, "is_available") and callable(ai_client.is_available):
        return bool(ai_client.is_available())
    return hasattr(ai_client, "transcribe_image") and callable(ai_client.transcribe_image)


def _join_wrapped_lines(lines: list[str]) -> str:
    """Join wrapped lines inside a PDF paragraph block cleanly for Chinese & English."""
    parts: list[str] = []
    for raw_line in lines:
        line = re.sub(r"[ \t]+", " ", raw_line).strip()
        if not line:
            continue
        if not parts:
            parts.append(line)
            continue
        prev = parts[-1]
        if _ASCII_WORD_CHAR_RE.match(prev[-1]) and _ASCII_WORD_CHAR_RE.match(line[0]):
            parts.append(" " + line)
        else:
            parts.append(line)
    return "".join(parts).strip()


def _clean_cell_text(raw: Any) -> str:
    if raw is None:
        return ""
    lines = [ln.strip() for ln in str(raw).replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    non_empty = [ln for ln in lines if ln]
    return " ".join(non_empty).strip()


def _format_excel_value(val: Any) -> str:
    """Format openpyxl cell values cleanly (dates, floats without binary noise, strings)."""
    if val is None:
        return ""
    if isinstance(val, dt.datetime):
        if val.hour == 0 and val.minute == 0 and val.second == 0:
            return val.strftime("%Y-%m-%d")
        return val.strftime("%Y-%m-%d %H:%M")
    if isinstance(val, dt.date):
        return val.strftime("%Y-%m-%d")
    if isinstance(val, bool):
        return "是" if val else "否"
    if isinstance(val, float):
        if val.is_integer():
            return str(int(val))
        rounded = round(val, 4)
        if abs(val - rounded) < 1e-9:
            return f"{rounded:g}"
        return f"{val:g}"
    return _clean_cell_text(val)


def _drop_empty_table_columns(rows: list[list[str]]) -> list[list[str]]:
    """Drop columns that are completely empty across every row of a table."""
    if not rows:
        return rows
    max_cols = max(len(r) for r in rows)
    if max_cols == 0:
        return rows
    non_empty_cols = [
        col_idx
        for col_idx in range(max_cols)
        if any(col_idx < len(r) and r[col_idx].strip() for r in rows)
    ]
    if not non_empty_cols:
        return []
    return [[r[c] if c < len(r) else "" for c in non_empty_cols] for r in rows]


def _format_table_row(cells: list[str]) -> str:
    """Join table row cells with ' | ' while preserving header-column alignment."""
    if not any(cell.strip() for cell in cells):
        return ""
    end = len(cells)
    while end > 0 and not cells[end - 1].strip():
        end -= 1
    return " | ".join(cell.strip() for cell in cells[:end])


def _check_relevance(plain_text: str) -> tuple[bool, list[str]]:
    warnings: list[str] = []
    stripped = plain_text.strip()
    if len(re.sub(r"\s+", "", stripped)) < 15:
        return False, ["提取文本过短（不足 15 个有效字符），无法识别为有效的交换项目通知。"]

    lowered = stripped.lower()
    hits = sum(1 for kw in NOTICE_RELEVANCE_KEYWORDS if kw.lower() in lowered)
    if hits < 2:
        warnings.append(
            "上传文本缺少常见交换项目关键词（如“交换/选拔/GPA/雅思/截止/学期”），疑似无关文件，请人工复核。"
        )
        return False, warnings
    return True, warnings


def _decode_text_bytes(content: bytes) -> str:
    for encoding in ("utf-8", "utf-8-sig", "gb18030", "gbk"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", errors="ignore")


def parse_raw_text(
    text: str,
    *,
    filename: str = "pasted_notice.txt",
    file_name: str | None = None,
) -> ParsedDocument:
    """Split raw notice text into non-empty paragraphs tagged as [正文第N段]."""
    resolved_name = file_name or filename or "pasted_notice.txt"
    if not isinstance(text, str):
        return ParsedDocument(
            filename=resolved_name,
            doc_type="text",
            tagged_text="",
            blocks=[],
            char_count=0,
            page_count=0,
            warnings=["输入文本格式无效，请粘贴通知正文或上传 PDF / Word / Excel / 图片文件。"],
            needs_manual_review=True,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            error_message="输入文本格式无效。",
        )

    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    raw_lines = [line.strip() for line in normalized.split("\n")]
    paragraphs = [line for line in raw_lines if line]

    if not paragraphs:
        return ParsedDocument(
            filename=resolved_name,
            doc_type="text",
            tagged_text="",
            blocks=[],
            char_count=0,
            page_count=0,
            warnings=["输入文本为空，请粘贴通知正文或上传 PDF / Word / Excel / 图片文件。"],
            needs_manual_review=True,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            error_message="输入文本为空。",
        )

    blocks = [
        DocumentBlock(
            location=f"正文第{idx}段",
            text=para,
            block_type="paragraph",
            page=1,
        )
        for idx, para in enumerate(paragraphs, start=1)
    ]
    tagged_text = "\n".join(block.tagged_line for block in blocks)
    char_count = _count_effective_chars(blocks)
    relevant, rel_warnings = _check_relevance("\n".join(paragraphs))

    return ParsedDocument(
        filename=resolved_name,
        doc_type="text",
        tagged_text=tagged_text,
        blocks=blocks,
        char_count=char_count,
        page_count=1,
        warnings=rel_warnings,
        needs_manual_review=False,
        is_scanned_or_empty=False,
        is_likely_relevant=relevant,
    )


def parse_document(
    file_bytes: bytes,
    filename: str,
    ai_client: Any | None = None,
) -> ParsedDocument:
    """Parse PDF, Word (.docx), Excel (.xlsx), images (.png/.jpg/.jpeg/.webp), or plain text.

    Never raises uncaught exceptions on invalid, corrupted, empty, or unsupported inputs.
    """
    safe_name = (filename or "uploaded_notice").strip() or "uploaded_notice"
    suffix = Path(safe_name).suffix.lower()

    if not isinstance(file_bytes, (bytes, bytearray)) or len(file_bytes) == 0:
        return ParsedDocument(
            filename=safe_name,
            doc_type=suffix.lstrip(".") or "unknown",
            tagged_text="",
            blocks=[],
            char_count=0,
            page_count=0,
            warnings=["上传文件为空（0 字节），无法提取有效文本，请人工复核或重新上传。"],
            needs_manual_review=True,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            error_message="上传文件为空。",
        )

    raw_bytes = bytes(file_bytes)

    if suffix == ".pdf":
        return _parse_pdf(raw_bytes, safe_name, ai_client=ai_client)
    if suffix == ".docx":
        return _parse_docx(raw_bytes, safe_name)
    if suffix == ".xlsx":
        return _parse_xlsx(raw_bytes, safe_name)
    if suffix == ".xls":
        return ParsedDocument(
            filename=safe_name,
            doc_type="xls",
            tagged_text="",
            blocks=[],
            char_count=0,
            page_count=0,
            warnings=[LEGACY_XLS_WARNING],
            needs_manual_review=True,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            error_message=LEGACY_XLS_WARNING,
        )
    if suffix in IMAGE_MIME_TYPES:
        return _parse_image(
            raw_bytes,
            safe_name,
            mime_type=IMAGE_MIME_TYPES[suffix],
            ai_client=ai_client,
        )
    if suffix in (".txt", ".md", ""):
        decoded = _decode_text_bytes(raw_bytes)
        return parse_raw_text(decoded, filename=safe_name)

    return ParsedDocument(
        filename=safe_name,
        doc_type="unsupported",
        tagged_text="",
        blocks=[],
        char_count=0,
        page_count=0,
        warnings=[
            f"暂不支持的文件格式「{suffix}」，目前支持 PDF（.pdf）、Word（.docx）、Excel（.xlsx）、"
            "图片（.png/.jpg/.jpeg/.webp）与纯文本（.txt/.md），请转换格式或粘贴文字后人工复核。"
        ],
        needs_manual_review=True,
        is_scanned_or_empty=True,
        is_likely_relevant=False,
        error_message=f"不支持的文件格式：{suffix}",
    )


def parse_document_bytes(
    file_name: str,
    content: bytes,
    ai_client: Any | None = None,
) -> ParsedDocument:
    """Backward-compatible wrapper around parse_document(file_bytes, filename, ai_client)."""
    return parse_document(content, file_name, ai_client=ai_client)


def _rect_overlap_ratio(
    inner_bbox: tuple[float, float, float, float],
    table_bbox: tuple[float, float, float, float],
) -> float:
    ix0, iy0, ix1, iy1 = inner_bbox
    tx0, ty0, tx1, ty1 = table_bbox
    inter_w = max(0.0, min(ix1, tx1) - max(ix0, tx0))
    inter_h = max(0.0, min(iy1, ty1) - max(iy0, ty0))
    inter_area = inter_w * inter_h
    inner_area = max(0.0, (ix1 - ix0) * (iy1 - iy0))
    if inner_area <= 0:
        return 0.0
    return inter_area / inner_area


def _transcribe_scanned_pdf_pages(
    doc: Any,
    *,
    filename: str,
    page_count: int,
    ai_client: Any,
) -> ParsedDocument:
    """Render first N pages of a scanned PDF at 200 DPI and transcribe via cloud vision."""
    max_pages = _get_vision_max_pdf_pages(ai_client)
    pages_to_scan = min(page_count, max_pages)
    vision_blocks: list[DocumentBlock] = []
    warnings: list[str] = []

    if page_count > max_pages:
        warnings.append(
            f"该扫描件 PDF 共 {page_count} 页，仅自动识别前 {max_pages} 页，其余页面请人工复核或拆分上传。"
        )

    for page_idx in range(1, pages_to_scan + 1):
        try:
            page = doc[page_idx - 1]
            pixmap = page.get_pixmap(dpi=200)
            png_bytes = pixmap.tobytes("png")
        except Exception as exc:
            warnings.append(f"扫描 PDF 第 {page_idx} 页渲染失败（{type(exc).__name__}），请人工核对该页。")
            continue

        try:
            transcribed = ai_client.transcribe_image(
                png_bytes,
                mime_type="image/png",
                page_hint=f"{filename} 第{page_idx}页",
            )
        except AIUnavailableError:
            return ParsedDocument(
                filename=filename,
                doc_type="pdf",
                tagged_text="",
                blocks=[],
                char_count=0,
                page_count=page_count,
                warnings=[SCANNED_PDF_WARNING, VISION_NO_KEY_WARNING],
                needs_manual_review=True,
                is_scanned_or_empty=True,
                is_likely_relevant=False,
                used_vision=False,
                vision_unavailable_no_key=True,
                error_message=VISION_NO_KEY_WARNING,
            )
        except VisionNotSupportedError as exc:
            return ParsedDocument(
                filename=filename,
                doc_type="pdf",
                tagged_text="",
                blocks=[],
                char_count=0,
                page_count=page_count,
                warnings=[SCANNED_PDF_WARNING, VISION_NO_KEY_WARNING, str(exc)],
                needs_manual_review=True,
                is_scanned_or_empty=True,
                is_likely_relevant=False,
                used_vision=False,
                vision_unavailable_no_key=False,
                error_message=str(exc),
            )
        except (AIClientError, Exception) as exc:
            warnings.append(f"扫描 PDF 第 {page_idx} 页视觉转写失败：{exc}")
            continue

        cleaned = (transcribed or "").strip()
        if cleaned:
            vision_blocks.append(
                DocumentBlock(
                    location=f"扫描PDF第{page_idx}页-视觉识别原文",
                    text=cleaned,
                    block_type="vision_page",
                    page=page_idx,
                )
            )

    warnings.append(VISION_REVIEW_WARNING)
    tagged_text = "\n".join(block.tagged_line for block in vision_blocks)
    char_count = _count_effective_chars(vision_blocks)

    if char_count == 0:
        warnings.insert(0, SCANNED_PDF_WARNING)
        return ParsedDocument(
            filename=filename,
            doc_type="pdf",
            tagged_text="",
            blocks=[],
            char_count=0,
            page_count=page_count,
            warnings=warnings,
            needs_manual_review=True,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            used_vision=True,
            error_message="扫描件 PDF 视觉识别未提取到有效文字，请人工复核或粘贴文字。",
        )

    relevant, rel_warnings = _check_relevance("\n".join(b.text for b in vision_blocks))
    warnings.extend(rel_warnings)

    return ParsedDocument(
        filename=filename,
        doc_type="pdf",
        tagged_text=tagged_text,
        blocks=vision_blocks,
        char_count=char_count,
        page_count=page_count,
        warnings=warnings,
        needs_manual_review=True,
        is_scanned_or_empty=False,
        is_likely_relevant=relevant,
        used_vision=True,
    )


def _parse_pdf(
    file_bytes: bytes,
    filename: str,
    *,
    ai_client: Any | None = None,
) -> ParsedDocument:
    try:
        import pymupdf as pdf_lib
    except ImportError:
        try:
            import fitz as pdf_lib  # type: ignore[no-redef]
        except ImportError as exc:
            return ParsedDocument(
                filename=filename,
                doc_type="pdf",
                tagged_text="",
                blocks=[],
                char_count=0,
                page_count=0,
                warnings=[f"未安装 PyMuPDF（pymupdf），无法解析 PDF，请人工复核：{exc}"],
                needs_manual_review=True,
                is_scanned_or_empty=True,
                is_likely_relevant=False,
                error_message="缺少 PyMuPDF 依赖。",
            )

    try:
        doc = pdf_lib.open(stream=file_bytes, filetype="pdf")
    except Exception:
        return ParsedDocument(
            filename=filename,
            doc_type="pdf",
            tagged_text="",
            blocks=[],
            char_count=0,
            page_count=0,
            warnings=[f"{SCANNED_PDF_WARNING}（PDF 文件可能已损坏或格式异常）。"],
            needs_manual_review=True,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            error_message="无法读取 PDF 文件，文件可能损坏。",
        )

    blocks: list[DocumentBlock] = []
    warnings: list[str] = []

    try:
        with doc:
            if getattr(doc, "is_encrypted", False):
                auth_ok = False
                try:
                    auth_ok = bool(doc.authenticate(""))
                except Exception:
                    auth_ok = False
                if not auth_ok:
                    return ParsedDocument(
                        filename=filename,
                        doc_type="pdf",
                        tagged_text="",
                        blocks=[],
                        char_count=0,
                        page_count=len(doc),
                        warnings=[SCANNED_PDF_WARNING],
                        needs_manual_review=True,
                        is_scanned_or_empty=True,
                        is_likely_relevant=False,
                        error_message="PDF 文件受加密保护。",
                    )

            page_count = len(doc)
            for page_idx, page in enumerate(doc, start=1):
                table_entries: list[tuple[float, float, tuple[float, float, float, float], list[list[Any]]]] = []
                try:
                    if hasattr(page, "find_tables"):
                        finder = page.find_tables()
                        for tbl in getattr(finder, "tables", []) or []:
                            bbox = tuple(float(v) for v in tbl.bbox)
                            rows = tbl.extract() or []
                            if rows:
                                table_entries.append((bbox[1], bbox[0], bbox, rows))
                except Exception:
                    table_entries = []

                table_bboxes = [entry[2] for entry in table_entries]

                positioned_items: list[tuple[float, float, str, Any]] = []
                for y0, x0, _bbox, rows in table_entries:
                    positioned_items.append((y0, x0, "table", rows))

                try:
                    raw_blocks = page.get_text("blocks") or []
                except Exception:
                    raw_blocks = []

                for blk in raw_blocks:
                    if len(blk) < 5:
                        continue
                    blk_type = blk[6] if len(blk) > 6 else 0
                    if blk_type != 0:
                        continue
                    bx0, by0, bx1, by1 = float(blk[0]), float(blk[1]), float(blk[2]), float(blk[3])
                    blk_text = str(blk[4] or "")
                    if not blk_text.strip():
                        continue
                    if any(_rect_overlap_ratio((bx0, by0, bx1, by1), tb) >= 0.5 for tb in table_bboxes):
                        continue
                    positioned_items.append((by0, bx0, "paragraph", blk_text))

                positioned_items.sort(key=lambda item: (round(item[0], 1), round(item[1], 1)))

                para_counter = 0
                table_counter = 0
                for _y0, _x0, kind, payload in positioned_items:
                    if kind == "paragraph":
                        sub_paras = re.split(r"\n\s*\n", str(payload).replace("\r\n", "\n"))
                        for sub in sub_paras:
                            joined = _join_wrapped_lines(sub.split("\n"))
                            if not joined:
                                continue
                            para_counter += 1
                            blocks.append(
                                DocumentBlock(
                                    location=f"第{page_idx}页-正文第{para_counter}段",
                                    text=joined,
                                    block_type="paragraph",
                                    page=page_idx,
                                )
                            )
                    elif kind == "table":
                        table_counter += 1
                        row_counter = 0
                        cleaned_rows = [
                            [_clean_cell_text(cell) for cell in (row or [])]
                            for row in payload
                        ]
                        cleaned_rows = _drop_empty_table_columns(cleaned_rows)
                        for cleaned_cells in cleaned_rows:
                            formatted_row = _format_table_row(cleaned_cells)
                            if not formatted_row:
                                continue
                            row_counter += 1
                            blocks.append(
                                DocumentBlock(
                                    location=f"第{page_idx}页-表{table_counter}第{row_counter}行",
                                    text=formatted_row,
                                    block_type="table_row",
                                    page=page_idx,
                                    table_index=table_counter,
                                    row_index=row_counter,
                                )
                            )

            tagged_text = "\n".join(block.tagged_line for block in blocks)
            char_count = _count_effective_chars(blocks)
            avg_chars_per_page = (char_count / page_count) if page_count > 0 else 0.0

            is_scanned_or_empty = (
                page_count == 0
                or char_count < SCANNED_PDF_MIN_TOTAL_CHARS
                or avg_chars_per_page < SCANNED_PDF_MIN_AVG_CHARS_PER_PAGE
            )
            if is_scanned_or_empty:
                if page_count > 0 and _client_supports_vision(ai_client):
                    return _transcribe_scanned_pdf_pages(
                        doc,
                        filename=filename,
                        page_count=page_count,
                        ai_client=ai_client,
                    )

                warnings.append(SCANNED_PDF_WARNING)
                if page_count > 0:
                    warnings.append(VISION_NO_KEY_WARNING)
                return ParsedDocument(
                    filename=filename,
                    doc_type="pdf",
                    tagged_text=tagged_text,
                    blocks=blocks,
                    char_count=char_count,
                    page_count=page_count,
                    warnings=warnings,
                    needs_manual_review=True,
                    is_scanned_or_empty=True,
                    is_likely_relevant=False,
                    used_vision=False,
                    vision_unavailable_no_key=(page_count > 0),
                    error_message=SCANNED_PDF_WARNING,
                )
    except Exception:
        return ParsedDocument(
            filename=filename,
            doc_type="pdf",
            tagged_text="",
            blocks=[],
            char_count=0,
            page_count=0,
            warnings=[f"{SCANNED_PDF_WARNING}（解析 PDF 页面内容时发生异常）。"],
            needs_manual_review=True,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            error_message="解析 PDF 内容失败。",
        )

    relevant, rel_warnings = _check_relevance("\n".join(b.text for b in blocks))
    warnings.extend(rel_warnings)

    return ParsedDocument(
        filename=filename,
        doc_type="pdf",
        tagged_text=tagged_text,
        blocks=blocks,
        char_count=char_count,
        page_count=page_count,
        warnings=warnings,
        needs_manual_review=False,
        is_scanned_or_empty=False,
        is_likely_relevant=relevant,
    )


def _parse_image(
    file_bytes: bytes,
    filename: str,
    *,
    mime_type: str,
    ai_client: Any | None = None,
) -> ParsedDocument:
    """Transcribe a standalone notice image via cloud vision API with mandatory manual review."""
    if not _client_supports_vision(ai_client):
        return ParsedDocument(
            filename=filename,
            doc_type="image",
            tagged_text="",
            blocks=[],
            char_count=0,
            page_count=1,
            warnings=[VISION_NO_KEY_WARNING],
            needs_manual_review=True,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            used_vision=False,
            vision_unavailable_no_key=True,
            error_message=VISION_NO_KEY_WARNING,
        )

    try:
        transcribed = ai_client.transcribe_image(
            file_bytes,
            mime_type=mime_type,
            page_hint=filename,
        )
    except AIUnavailableError:
        return ParsedDocument(
            filename=filename,
            doc_type="image",
            tagged_text="",
            blocks=[],
            char_count=0,
            page_count=1,
            warnings=[VISION_NO_KEY_WARNING],
            needs_manual_review=True,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            used_vision=False,
            vision_unavailable_no_key=True,
            error_message=VISION_NO_KEY_WARNING,
        )
    except VisionNotSupportedError as exc:
        return ParsedDocument(
            filename=filename,
            doc_type="image",
            tagged_text="",
            blocks=[],
            char_count=0,
            page_count=1,
            warnings=[VISION_NO_KEY_WARNING, str(exc)],
            needs_manual_review=True,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            used_vision=False,
            vision_unavailable_no_key=False,
            error_message=str(exc),
        )
    except (AIClientError, Exception) as exc:
        return ParsedDocument(
            filename=filename,
            doc_type="image",
            tagged_text="",
            blocks=[],
            char_count=0,
            page_count=1,
            warnings=[f"图片视觉识别调用失败，请对照原图人工录入或粘贴文字：{exc}"],
            needs_manual_review=True,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            used_vision=True,
            error_message=str(exc),
        )

    cleaned = (transcribed or "").strip()
    if not cleaned:
        return ParsedDocument(
            filename=filename,
            doc_type="image",
            tagged_text="",
            blocks=[],
            char_count=0,
            page_count=1,
            warnings=[VISION_REVIEW_WARNING, "视觉模型未从图片中识别出有效文字，请确认图片清晰度或改用粘贴文字。"],
            needs_manual_review=True,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            used_vision=True,
            error_message="视觉识别返回内容为空。",
        )

    block = DocumentBlock(
        location="图片-视觉识别原文",
        text=cleaned,
        block_type="vision_image",
        page=1,
    )
    blocks = [block]
    tagged_text = block.tagged_line
    char_count = _count_effective_chars(blocks)
    relevant, rel_warnings = _check_relevance(cleaned)

    warnings = [VISION_REVIEW_WARNING, *rel_warnings]
    return ParsedDocument(
        filename=filename,
        doc_type="image",
        tagged_text=tagged_text,
        blocks=blocks,
        char_count=char_count,
        page_count=1,
        warnings=warnings,
        needs_manual_review=True,
        is_scanned_or_empty=False,
        is_likely_relevant=relevant,
        used_vision=True,
    )


def _is_two_row_header(
    row0_idx_1based: int,
    row0: list[str],
    row1: list[str],
    *,
    used_col_count: int,
    horizontal_merges_by_row: dict[int, list[tuple[int, int]]],
    vertical_header_merges: set[tuple[int, int]],
) -> bool:
    """Detect whether row0 + row1 form a two-level Excel header."""
    if not any(cell.strip() for cell in row1):
        return False

    # Signal 1: vertical merge spanning exactly row0 -> row1 (e.g., "国家/地区" merged across rows 1-2)
    if (row0_idx_1based, row0_idx_1based + 1) in vertical_header_merges:
        return True

    # Signal 2: horizontal group merge in row0 (not spanning the full table) with sub-labels in row1
    h_merges = horizontal_merges_by_row.get(row0_idx_1based, [])
    for min_c, max_c in h_merges:
        span = max_c - min_c + 1
        if 1 < span < used_col_count:
            sub_vals = {row1[c - 1] for c in range(min_c, min(max_c, len(row1)) + 1) if row1[c - 1]}
            if len(sub_vals) >= 2:
                return True

    # Signal 3: repeated adjacent group header text in row0 with distinct non-data sub-headers in row1
    has_adjacent_repeat = any(
        row0[i] and row0[i] == row0[i + 1] and row1[i] != row1[i + 1]
        for i in range(len(row0) - 1)
    )
    if has_adjacent_repeat:
        non_empty_r1 = [v for v in row1 if v]
        if non_empty_r1 and not any(_DATA_VALUE_HINT_RE.search(v) for v in non_empty_r1):
            return True

    return False


def _parse_xlsx(file_bytes: bytes, filename: str) -> ParsedDocument:
    """Parse Excel (.xlsx) project summary sheets with full merged-cell backfill."""
    try:
        import openpyxl
    except ImportError as exc:
        return ParsedDocument(
            filename=filename,
            doc_type="xlsx",
            tagged_text="",
            blocks=[],
            char_count=0,
            page_count=0,
            warnings=[f"未安装 openpyxl，无法解析 Excel（.xlsx）表格，请人工复核：{exc}"],
            needs_manual_review=True,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            error_message="缺少 openpyxl 依赖。",
        )

    try:
        # IMPORTANT: Do NOT set read_only=True because openpyxl cannot inspect merged_cells in read-only mode
        workbook = openpyxl.load_workbook(BytesIO(file_bytes), data_only=True)
    except Exception:
        return ParsedDocument(
            filename=filename,
            doc_type="xlsx",
            tagged_text="",
            blocks=[],
            char_count=0,
            page_count=0,
            warnings=["无法读取该 Excel（.xlsx）文件，文件可能已损坏或受密码保护，请人工复核或另存后重试。"],
            needs_manual_review=True,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            error_message="Excel 文件损坏或无法读取。",
        )

    blocks: list[DocumentBlock] = []
    warnings: list[str] = []
    large_sheet_warned = False
    sheet_count = 0

    try:
        for ws in workbook.worksheets:
            max_row = ws.max_row or 0
            max_col = ws.max_column or 0
            if max_row == 0 or max_col == 0:
                continue

            # Step 1: Load raw dense grid
            raw_grid: list[list[Any]] = [
                [ws.cell(row=r, column=c).value for c in range(1, max_col + 1)]
                for r in range(1, max_row + 1)
            ]

            # Step 2: Backfill EVERY merged range with its top-left cell value
            horizontal_merges_by_row: dict[int, list[tuple[int, int]]] = {}
            vertical_header_merges: set[tuple[int, int]] = set()
            for merged_range in list(ws.merged_cells.ranges):
                min_col, min_row, rng_max_col, rng_max_row = merged_range.bounds
                top_left_val = raw_grid[min_row - 1][min_col - 1]
                for r in range(min_row, rng_max_row + 1):
                    for c in range(min_col, rng_max_col + 1):
                        raw_grid[r - 1][c - 1] = top_left_val
                if rng_max_col > min_col:
                    horizontal_merges_by_row.setdefault(min_row, []).append((min_col, rng_max_col))
                if rng_max_row > min_row:
                    vertical_header_merges.add((min_row, rng_max_row))

            # Step 3: Format cells to clean strings and find active non-empty columns
            str_grid: list[list[str]] = [
                [_format_excel_value(v) for v in row] for row in raw_grid
            ]
            active_cols = [
                c
                for c in range(max_col)
                if any(str_grid[r][c] for r in range(max_row))
            ]
            if not active_cols:
                continue

            sheet_count += 1
            col_count = len(active_cols)

            # Build (1-based excel row number, values across active_cols) for non-empty rows
            non_empty_rows: list[tuple[int, list[str]]] = []
            for r_idx in range(max_row):
                vals = [str_grid[r_idx][c] for c in active_cols]
                if any(vals):
                    non_empty_rows.append((r_idx + 1, vals))

            if not non_empty_rows:
                continue

            # Step 4: Detect title/banner rows before the actual header row
            header_pos = 0
            while header_pos < len(non_empty_rows) - 1:
                excel_r, vals = non_empty_rows[header_pos]
                unique_vals = {v for v in vals if v}
                next_unique = {v for v in non_empty_rows[header_pos + 1][1] if v}
                if len(unique_vals) == 1 and col_count >= 2 and len(next_unique) >= 2:
                    banner_text = next(iter(unique_vals))
                    blocks.append(
                        DocumentBlock(
                            location=f"附件表: {ws.title} 第{excel_r}行",
                            text=banner_text,
                            block_type="excel_row",
                            row_index=excel_r,
                            sheet_name=ws.title,
                        )
                    )
                    header_pos += 1
                    continue
                break

            header_excel_r, header_row0 = non_empty_rows[header_pos]
            data_start_pos = header_pos + 1

            # Step 5: Detect optional two-row multi-level header (must be adjacent in Excel)
            headers: list[str]
            if (
                header_pos + 1 < len(non_empty_rows)
                and non_empty_rows[header_pos + 1][0] == header_excel_r + 1
                and _is_two_row_header(
                    header_excel_r,
                    header_row0,
                    non_empty_rows[header_pos + 1][1],
                    used_col_count=col_count,
                    horizontal_merges_by_row=horizontal_merges_by_row,
                    vertical_header_merges=vertical_header_merges,
                )
            ):
                header_row1 = non_empty_rows[header_pos + 1][1]
                headers = []
                for idx, (top, sub) in enumerate(zip(header_row0, header_row1), start=1):
                    if top and sub:
                        headers.append(top if top == sub else f"{top}-{sub}")
                    else:
                        headers.append(top or sub or f"列{idx}")
                data_start_pos = header_pos + 2
            else:
                headers = [val or f"列{idx}" for idx, val in enumerate(header_row0, start=1)]

            # Step 6: Emit each valid data row with header-keyed pairs
            sheet_data_rows = 0
            for excel_r, row_vals in non_empty_rows[data_start_pos:]:
                kv_pairs = [
                    f"{hdr}: {val}"
                    for hdr, val in zip(headers, row_vals)
                    if val.strip()
                ]
                if not kv_pairs:
                    continue
                sheet_data_rows += 1
                blocks.append(
                    DocumentBlock(
                        location=f"附件表: {ws.title} 第{excel_r}行",
                        text=" | ".join(kv_pairs),
                        block_type="excel_row",
                        row_index=excel_r,
                        sheet_name=ws.title,
                    )
                )

            # Fallback if sheet had only 1 non-empty row (no separate data rows)
            if sheet_data_rows == 0 and header_pos < len(non_empty_rows):
                non_empty_cells = [v for v in header_row0 if v]
                if non_empty_cells:
                    blocks.append(
                        DocumentBlock(
                            location=f"附件表: {ws.title} 第{header_excel_r}行",
                            text=" | ".join(non_empty_cells),
                            block_type="excel_row",
                            row_index=header_excel_r,
                            sheet_name=ws.title,
                        )
                    )

            if sheet_data_rows > EXCEL_LARGE_SHEET_ROW_THRESHOLD and not large_sheet_warned:
                warnings.append(EXCEL_MULTI_PROJECT_WARNING)
                large_sheet_warned = True
    finally:
        try:
            workbook.close()
        except Exception:
            pass

    tagged_text = "\n".join(block.tagged_line for block in blocks)
    char_count = _count_effective_chars(blocks)

    if char_count < 10:
        return ParsedDocument(
            filename=filename,
            doc_type="xlsx",
            tagged_text=tagged_text,
            blocks=blocks,
            char_count=char_count,
            page_count=sheet_count,
            warnings=["Excel 工作簿内容为空或有效字符过少，请人工复核原表格。"],
            needs_manual_review=True,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            error_message="Excel 表格内容为空。",
        )

    relevant, rel_warnings = _check_relevance("\n".join(b.text for b in blocks))
    warnings.extend(rel_warnings)

    return ParsedDocument(
        filename=filename,
        doc_type="xlsx",
        tagged_text=tagged_text,
        blocks=blocks,
        char_count=char_count,
        page_count=sheet_count,
        warnings=warnings,
        needs_manual_review=False,
        is_scanned_or_empty=False,
        is_likely_relevant=relevant,
    )


def _extract_docx_cell_text(cell: Any) -> str:
    """Extract paragraph text and any nested table rows inside a Word cell cleanly."""
    segments: list[str] = []
    for para in cell.paragraphs:
        txt = para.text.strip()
        if txt:
            segments.append(re.sub(r"\s+", " ", txt))
    for nested_tbl in cell.tables:
        nested_rows: list[str] = []
        for nrow in nested_tbl.rows:
            seen_tc: set[int] = set()
            ncells: list[str] = []
            for ncell in nrow.cells:
                tc_id = id(ncell._tc)
                if tc_id in seen_tc:
                    continue
                seen_tc.add(tc_id)
                ntxt = _extract_docx_cell_text(ncell)
                if ntxt:
                    ncells.append(ntxt)
            if ncells:
                nested_rows.append(" / ".join(ncells))
        if nested_rows:
            segments.append("；".join(nested_rows))
    return " ".join(segments).strip()


def _parse_docx(file_bytes: bytes, filename: str) -> ParsedDocument:
    try:
        from docx import Document
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError as exc:
        return ParsedDocument(
            filename=filename,
            doc_type="docx",
            tagged_text="",
            blocks=[],
            char_count=0,
            page_count=0,
            warnings=[f"未安装 python-docx，无法解析 Word 文档，请人工复核：{exc}"],
            needs_manual_review=True,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            error_message="缺少 python-docx 依赖。",
        )

    try:
        document = Document(BytesIO(file_bytes))
    except Exception:
        return ParsedDocument(
            filename=filename,
            doc_type="docx",
            tagged_text="",
            blocks=[],
            char_count=0,
            page_count=0,
            warnings=["无法读取该 Word（.docx）文件，文件可能已损坏或为旧版 .doc 格式，请人工复核或粘贴文字。"],
            needs_manual_review=True,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            error_message="Word 文件损坏或格式无效。",
        )

    blocks: list[DocumentBlock] = []
    para_counter = 0
    table_counter = 0

    try:
        body = document.element.body
        for child in body.iterchildren():
            tag = child.tag
            if tag.endswith("}p"):
                para = Paragraph(child, document)
                text = re.sub(r"\s+", " ", para.text or "").strip()
                if not text:
                    continue
                para_counter += 1
                blocks.append(
                    DocumentBlock(
                        location=f"正文第{para_counter}段",
                        text=text,
                        block_type="paragraph",
                        page=1,
                    )
                )
            elif tag.endswith("}tbl"):
                table = Table(child, document)
                table_counter += 1
                row_counter = 0
                raw_table_rows: list[list[str]] = []
                for row in table.rows:
                    seen_tc_ids: set[int] = set()
                    row_cells: list[str] = []
                    for cell in row.cells:
                        tc_id = id(cell._tc)
                        if tc_id in seen_tc_ids:
                            continue
                        seen_tc_ids.add(tc_id)
                        row_cells.append(_extract_docx_cell_text(cell))
                    raw_table_rows.append(row_cells)
                for row_cells in _drop_empty_table_columns(raw_table_rows):
                    formatted_row = _format_table_row(row_cells)
                    if not formatted_row:
                        continue
                    row_counter += 1
                    blocks.append(
                        DocumentBlock(
                            location=f"附件表{table_counter}第{row_counter}行",
                            text=formatted_row,
                            block_type="table_row",
                            page=1,
                            table_index=table_counter,
                            row_index=row_counter,
                        )
                    )
    except Exception:
        return ParsedDocument(
            filename=filename,
            doc_type="docx",
            tagged_text="",
            blocks=[],
            char_count=0,
            page_count=0,
            warnings=["解析 Word 文档结构时发生异常，请人工复核或粘贴正文文字。"],
            needs_manual_review=True,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            error_message="解析 Word 内容失败。",
        )

    tagged_text = "\n".join(block.tagged_line for block in blocks)
    char_count = _count_effective_chars(blocks)

    if char_count < 20:
        return ParsedDocument(
            filename=filename,
            doc_type="docx",
            tagged_text=tagged_text,
            blocks=blocks,
            char_count=char_count,
            page_count=1 if blocks else 0,
            warnings=["Word 文档内容为空或有效字符过少，无法提取有效通知，请人工复核或粘贴文字。"],
            needs_manual_review=True,
            is_scanned_or_empty=True,
            is_likely_relevant=False,
            error_message="Word 文档有效内容为空或过少。",
        )

    relevant, rel_warnings = _check_relevance("\n".join(b.text for b in blocks))

    return ParsedDocument(
        filename=filename,
        doc_type="docx",
        tagged_text=tagged_text,
        blocks=blocks,
        char_count=char_count,
        page_count=1,
        warnings=rel_warnings,
        needs_manual_review=False,
        is_scanned_or_empty=False,
        is_likely_relevant=relevant,
    )
