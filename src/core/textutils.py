"""Small text helpers shared by the API clients and worker."""
from __future__ import annotations

import html
import re
from html.parser import HTMLParser

_BLOCK_TAGS = {"br", "p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs) -> None:  # noqa: ANN001
        if tag in ("script", "style"):
            self._skip_depth += 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style") and self._skip_depth:
            self._skip_depth -= 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self.parts.append(data)


def strip_html(value: str | None) -> str:
    """Convert hh.ru HTML descriptions to readable plain text."""
    if not value:
        return ""
    if "<" not in value and "&" not in value:
        return normalize_whitespace(value)
    parser = _TextExtractor()
    try:
        parser.feed(value)
        parser.close()
        text = "".join(parser.parts)
    except Exception:  # malformed markup — degrade gracefully
        text = re.sub(r"<[^>]+>", " ", value)
        text = html.unescape(text)
    return normalize_whitespace(text)


def normalize_whitespace(value: str) -> str:
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = re.sub(r"[ \t\f\v]+", " ", value)
    value = re.sub(r" *\n *", "\n", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def truncate(value: str, limit: int, suffix: str = "…") -> str:
    value = value.strip()
    if len(value) <= limit:
        return value
    return value[: max(0, limit - len(suffix))].rstrip() + suffix


def split_words(value: str | list[str] | None) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        items = re.split(r"[,;\n]+", value)
    else:
        items = list(value)
    return [str(item).strip().casefold() for item in items if str(item).strip()]


def contains_any(text: str, words: list[str]) -> str | None:
    """Return first stop word found in text (case-insensitive)."""
    haystack = (text or "").casefold()
    for word in words:
        if word and word in haystack:
            return word
    return None


def salary_text(salary: dict | None) -> str:
    if not salary:
        return ""
    parts: list[str] = []
    if salary.get("from"):
        parts.append(f"от {salary['from']:,}".replace(",", " "))
    if salary.get("to"):
        parts.append(f"до {salary['to']:,}".replace(",", " "))
    text = " ".join(parts)
    currency = salary.get("currency")
    if currency:
        text = f"{text} {currency}".strip()
    if salary.get("gross") is False:
        text += " (на руки)"
    return text.strip()
