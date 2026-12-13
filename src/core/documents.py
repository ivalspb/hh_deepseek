"""Render the tailored resume and cover letter to ``.docx`` attachments."""
from __future__ import annotations

import re
from pathlib import Path

DOCX_MAIN = "application"
DOCX_SUBTYPE = "vnd.openxmlformats-officedocument.wordprocessingml.document"

_HEADING_RE = re.compile(r"^\s*#{1,3}\s+(.*)$")


class DocumentError(Exception):
    pass


def _document_class():
    try:
        from docx import Document
    except ImportError as exc:  # pragma: no cover - python-docx is in requirements
        raise DocumentError(
            "Для DOCX установите python-docx: pip install -r requirements.txt"
        ) from exc
    return Document


def _add_lines(document, text: str) -> None:
    for raw in (text or "").replace("\r\n", "\n").split("\n"):
        line = raw.rstrip()
        if not line.strip():
            document.add_paragraph()
            continue
        match = _HEADING_RE.match(line)
        if match:
            document.add_heading(match.group(1).strip(), level=1)
        else:
            document.add_paragraph(line)


def build_documents(
    vacancy_name: str,
    employer: str,
    tailored_resume: str,
    cover_letter: str,
    output_dir: str | Path,
) -> dict[str, Path]:
    """Create ``resume.docx`` and ``cover_letter.docx`` in ``output_dir``."""
    document_class = _document_class()
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)

    resume = document_class()
    resume.add_heading("Резюме", level=0)
    subtitle = f"Под вакансию: {vacancy_name or '—'}"
    if employer:
        subtitle += f" — {employer}"
    resume.add_paragraph(subtitle)
    _add_lines(resume, tailored_resume or "(модель не вернула адаптированное резюме)")
    resume_path = target / "resume.docx"
    resume.save(str(resume_path))

    letter = document_class()
    letter.add_heading("Сопроводительное письмо", level=0)
    if vacancy_name:
        letter.add_paragraph(f"Вакансия: {vacancy_name}")
    _add_lines(letter, cover_letter or "")
    letter_path = target / "cover_letter.docx"
    letter.save(str(letter_path))

    return {"resume": resume_path, "letter": letter_path}


def build_attachments(
    vacancy_id: str,
    vacancy_name: str,
    employer: str,
    tailored_resume: str,
    cover_letter: str,
    base_dir: str | Path,
) -> list[tuple[str, bytes, str, str]]:
    """Return ``(filename, data, maintype, subtype)`` tuples for the e-mail."""
    target = Path(base_dir) / str(vacancy_id)
    documents = build_documents(vacancy_name, employer, tailored_resume, cover_letter, target)
    result: list[tuple[str, bytes, str, str]] = []
    for path in documents.values():
        if path.exists():
            result.append((path.name, path.read_bytes(), DOCX_MAIN, DOCX_SUBTYPE))
    return result
