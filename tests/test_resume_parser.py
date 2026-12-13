from __future__ import annotations

import pytest

from src.core.resume_parser import ResumeParseError, extract_text


def test_txt_utf8(tmp_path):
    path = tmp_path / "resume.txt"
    path.write_text("Python разработчик\nОпыт 5 лет", encoding="utf-8")
    text = extract_text(path)
    assert "Python разработчик" in text
    assert "Опыт 5 лет" in text


def test_txt_cp1251(tmp_path):
    path = tmp_path / "resume.txt"
    path.write_bytes("Опыт работы".encode("cp1251"))
    assert extract_text(path) == "Опыт работы"


def test_unsupported_extension(tmp_path):
    path = tmp_path / "resume.rtf"
    path.write_text("x", encoding="utf-8")
    with pytest.raises(ResumeParseError):
        extract_text(path)


def test_missing_file(tmp_path):
    with pytest.raises(ResumeParseError):
        extract_text(tmp_path / "missing.pdf")
