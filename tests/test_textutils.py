from __future__ import annotations

from src.core.textutils import contains_any, salary_text, strip_html, truncate


def test_strip_html_removes_tags_and_scripts():
    html = "<p>Hello <b>world</b></p><script>evil()</script><br>Line"
    text = strip_html(html)
    assert "Hello world" in text
    assert "evil" not in text
    assert "Line" in text


def test_salary_text():
    assert salary_text({"from": 100000, "to": 150000, "currency": "RUR"}) == (
        "от 100 000 до 150 000 RUR"
    )
    assert salary_text(None) == ""
    assert salary_text({"from": 90000, "currency": "RUR", "gross": False}).endswith(
        "(на руки)"
    )


def test_contains_any_case_insensitive():
    assert contains_any("Senior Python Developer", ["python"]) == "python"
    assert contains_any("Manager", ["python"]) is None


def test_truncate():
    assert truncate("abcdef", 4) == "abc…"
    assert truncate("abc", 10) == "abc"
