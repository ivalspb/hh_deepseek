"""Tests for DOCX generation of tailored resume and cover letter attachments."""
from __future__ import annotations

from src.core import documents


def test_build_documents_creates_docx(tmp_path):
    docs = documents.build_documents(
        "Python Developer", "ACME", "# Опыт\nPython, FastAPI", "Здравствуйте!", tmp_path
    )
    assert docs["resume"].exists()
    assert docs["letter"].exists()
    from docx import Document

    text = "\n".join(paragraph.text for paragraph in Document(str(docs["resume"])).paragraphs)
    assert "FastAPI" in text
    letter_text = "\n".join(
        paragraph.text for paragraph in Document(str(docs["letter"])).paragraphs
    )
    assert "Здравствуйте" in letter_text


def test_build_attachments_returns_docx_tuples(tmp_path):
    attachments = documents.build_attachments(
        "42", "Dev", "ACME", "Резюме под вакансию", "Письмо", tmp_path
    )
    names = sorted(item[0] for item in attachments)
    assert names == ["cover_letter.docx", "resume.docx"]
    for _, data, maintype, subtype in attachments:
        assert data[:2] == b"PK"  # docx is a zip archive
        assert maintype == documents.DOCX_MAIN
        assert subtype == documents.DOCX_SUBTYPE
