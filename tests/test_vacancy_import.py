"""Tests for importing a vacancy from a public URL (offline via MockTransport)."""
from __future__ import annotations

import httpx
import pytest

from src.core.vacancy_import import VacancyImportError, fetch_vacancy_from_url

HH_HTML = """<!doctype html><html><head>
<meta property="og:title" content="Python Developer — Москва">
</head><body>
<h1 data-qa="vacancy-title">Python Developer</h1>
<a data-qa="vacancy-company-name">ACME</a>
<span data-qa="vacancy-view-location">Москва</span>
<span data-qa="vacancy-salary">от 200 000 ₽</span>
<div data-qa="vacancy-description"><p>Ищем Python-разработчика.</p>
<ul><li>FastAPI</li></ul></div>
</body></html>"""


def _client(html: str, status: int = 200) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status, text=html, headers={"content-type": "text/html; charset=utf-8"}
        )

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_parse_hh_vacancy():
    record = fetch_vacancy_from_url(
        "https://hh.ru/vacancy/123456?query=1", client=_client(HH_HTML)
    )
    assert record["vacancy_id"] == "123456"
    assert record["name"] == "Python Developer"
    assert record["employer"] == "ACME"
    assert record["area"] == "Москва"
    assert record["salary"] == "от 200 000 ₽"
    assert "FastAPI" in record["description"]
    assert record["source"] == "hh.ru"


def test_generic_og_fallback():
    html = (
        '<html><head><meta property="og:title" content="Backend Dev">'
        '<meta property="og:description" content="Great role"></head>'
        "<body><p>Body text</p></body></html>"
    )
    record = fetch_vacancy_from_url("https://example.com/job/1", client=_client(html))
    assert record["name"] == "Backend Dev"
    assert "Great role" in record["description"]


def test_http_error_raises():
    with pytest.raises(VacancyImportError):
        fetch_vacancy_from_url("https://example.com/job/1", client=_client("", status=404))


def test_empty_url_raises():
    with pytest.raises(VacancyImportError):
        fetch_vacancy_from_url("   ")
