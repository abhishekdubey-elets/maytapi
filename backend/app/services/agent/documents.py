"""Document text extraction (PDF, TXT, Markdown, DOCX) and structure-aware chunking."""

from __future__ import annotations

import io
import re
from itertools import pairwise

from app.core.errors import ValidationAppError

SUPPORTED_TYPES = {
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
_MAX_PDF_PAGES = 500
_SEPARATORS = ["\n\n", "\n", ". ", " "]


def detect_type(filename: str | None, mime_type: str | None) -> str:
    name = (filename or "").lower()
    for ext, mime in SUPPORTED_TYPES.items():
        if name.endswith(ext):
            return mime
    if mime_type in SUPPORTED_TYPES.values():
        return mime_type  # type: ignore[return-value]
    raise ValidationAppError("Unsupported file type. Upload PDF, TXT, Markdown or DOCX.", code="unsupported_document")


class ExtractionError(Exception):
    """Carries a user-safe message; the cause stays in logs."""


def extract_text(data: bytes, mime_type: str) -> str:
    try:
        if mime_type == "application/pdf":
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                raise ExtractionError("Encrypted PDFs are not supported.")
            return "\n\n".join((p.extract_text() or "") for p in reader.pages[:_MAX_PDF_PAGES])
        if mime_type.endswith("wordprocessingml.document"):
            from docx import Document as DocxDocument

            doc = DocxDocument(io.BytesIO(data))
            parts = [p.text for p in doc.paragraphs]
            for table in doc.tables:
                parts += [" | ".join(cell.text for cell in row.cells) for row in table.rows]
            return "\n".join(parts)
        if mime_type in {"text/plain", "text/markdown"}:
            return data.decode("utf-8", errors="replace")
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError("The document could not be read.") from exc
    raise ExtractionError("Unsupported file type.")


def normalize_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\x00", "")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _split(text: str, size: int, seps: list[str]) -> list[str]:
    if len(text) <= size:
        return [text]
    if not seps:
        return [text[i : i + size] for i in range(0, len(text), size)]
    sep, rest = seps[0], seps[1:]
    out: list[str] = []
    buf = ""
    for piece in text.split(sep):
        candidate = f"{buf}{sep}{piece}" if buf else piece
        if len(candidate) <= size:
            buf = candidate
            continue
        if buf:
            out.append(buf)
        if len(piece) > size:
            out.extend(_split(piece, size, rest))
            buf = ""
        else:
            buf = piece
    if buf:
        out.append(buf)
    return out


def chunk_text(text: str, *, size: int, overlap: int) -> list[str]:
    """Recursive chunking (paragraph -> line -> sentence -> word) with word-aligned overlap."""
    if overlap >= size:
        raise ValueError("overlap must be smaller than chunk size")
    text = normalize_text(text)
    if not text:
        return []
    base = [c.strip() for c in _split(text, size, _SEPARATORS) if c.strip()]
    if overlap <= 0 or len(base) < 2:
        return base
    chunks = [base[0]]
    for prev, cur in pairwise(base):
        tail = prev[-overlap:]
        space = tail.find(" ")
        tail = tail[space + 1 :] if 0 <= space < len(tail) - 1 else tail
        chunks.append(f"{tail} {cur}".strip())
    return chunks
