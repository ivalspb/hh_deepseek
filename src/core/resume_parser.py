"""Import a base resume from PDF, DOCX or TXT for the LLM context."""
from __future__ import annotations

from pathlib import Path

from src.core.textutils import normalize_whitespace

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
MAX_RESUME_CHARS = 60_000


class ResumeParseError(Exception):
    pass


def extract_text(path: str | Path) -> str:
    file_path = Path(path)
    if not file_path.exists():
        raise ResumeParseError(f"Файл не найден: {file_path}")
    suffix = file_path.suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ResumeParseError(
            f"Неподдерживаемый формат {suffix or '(без расширения)'}. "
            "Поддерживаются PDF, DOCX и TXT."
        )
    try:
        if suffix == ".pdf":
            text = _extract_pdf(file_path)
        elif suffix == ".docx":
            text = _extract_docx(file_path)
        else:
            text = _extract_txt(file_path)
    except ResumeParseError:
        raise
    except Exception as exc:
        raise ResumeParseError(f"Не удалось прочитать {file_path.name}: {exc}") from exc

    text = normalize_whitespace(text)
    if not text:
        raise ResumeParseError(
            "В файле не найден текст. Если это скан PDF, сохраните резюме как DOCX/TXT "
            "или используйте PDF с текстовым слоем."
        )
    return text[:MAX_RESUME_CHARS]


def _extract_pdf(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ResumeParseError(
            "Для импорта PDF установите pypdf: pip install -r requirements.txt"
        ) from exc
    reader = PdfReader(str(path))
    chunks = [(page.extract_text() or "") for page in reader.pages]
    return "\n".join(chunks)


def _extract_docx(path: Path) -> str:
    try:
        from docx import Document
    except ImportError as exc:
        raise ResumeParseError(
            "Для импорта DOCX установите python-docx: pip install -r requirements.txt"
        ) from exc
    document = Document(str(path))
    lines = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                if cell.text.strip():
                    lines.append(cell.text)
    return "\n".join(lines)


def _extract_txt(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")
