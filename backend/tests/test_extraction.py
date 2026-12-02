import io

import pymupdf
import pytest
from docx import Document

from app.services.extraction import ExtractionError, extract_text


def test_txt():
    assert extract_text("a.txt", b"Step 1: receive\nStep 2: approve  ") == "Step 1: receive\nStep 2: approve"


def test_docx_paragraphs_and_tables():
    d = Document()
    d.add_paragraph("Submit request")
    t = d.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text = "Manager"
    t.rows[0].cells[1].text = "Approve"
    buf = io.BytesIO()
    d.save(buf)
    out = extract_text("sop.docx", buf.getvalue())
    assert "Submit request" in out and "Manager | Approve" in out


def test_pdf():
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Invoice review step")
    assert "Invoice review step" in extract_text("sop.pdf", doc.tobytes())


def test_unsupported_type():
    with pytest.raises(ExtractionError):
        extract_text("a.exe", b"x")


def test_empty_text():
    with pytest.raises(ExtractionError):
        extract_text("a.txt", b"   ")


def test_corrupt_pdf():
    with pytest.raises(ExtractionError):
        extract_text("a.pdf", b"not a pdf")


def test_markdown_and_html():
    assert extract_text("sop.md", b"# Steps\n1. Receive\n") == "# Steps\n1. Receive"
    assert extract_text("a.csv", b"step,owner\n1,Ana") == "step,owner\n1,Ana"
    out = extract_text("a.html", b"<h1>SOP</h1><script>x()</script><p>Receive &amp; check</p>")
    assert "SOP" in out and "Receive & check" in out and "x()" not in out
