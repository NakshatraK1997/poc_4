"""Text extraction for SOP documents (PDF, DOCX and plain-text formats such as TXT, MD, CSV, JSON, HTML)."""
import io
import re
from html import unescape

import pymupdf
from docx import Document

TEXT_EXTENSIONS = {".txt", ".md", ".markdown", ".csv", ".json", ".log", ".rst"}
HTML_EXTENSIONS = {".html", ".htm"}
ALLOWED_EXTENSIONS = {".pdf", ".docx"} | TEXT_EXTENSIONS | HTML_EXTENSIONS


class ExtractionError(Exception):
    pass


def _pdf(data: bytes) -> str:
    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            return "\n".join(page.get_text() for page in doc)
    except Exception as exc:
        raise ExtractionError(f"Could not read PDF: {exc}") from exc


def _docx(data: bytes) -> str:
    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:
        raise ExtractionError(f"Could not read DOCX: {exc}") from exc
    lines = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            lines.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n".join(lines)


def _txt(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeError:
            continue
    raise ExtractionError("Could not decode text file")


def _html(data: bytes) -> str:
    raw = _txt(data)
    raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<(br|/p|/div|/li|/tr|/h[1-6])\b[^>]*>", chr(10), raw)
    return unescape(re.sub(r"<[^>]+>", " ", raw))


def extract_text(filename: str, data: bytes) -> str:
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise ExtractionError(f"Unsupported file type '{ext}'. Use PDF, DOCX, TXT, MD, CSV, JSON or HTML.")
    reader = _pdf if ext == ".pdf" else _docx if ext == ".docx" else _html if ext in HTML_EXTENSIONS else _txt
    text = reader(data)
    text = "\n".join(line.rstrip() for line in text.splitlines()).strip()
    if not text:
        raise ExtractionError("No text could be extracted (scanned/empty document?).")
    return text
