"""Tests for importing a vacancy from a public URL (offline via MockTransport)."""
from __future__ import annotations

import httpx
import pytest

from src.core.vacancy_import import (
    VacancyImportError,
    extract_vacancy_urls,
    fetch_vacancy_from_url,
    is_vacancy_url,
    resolve_area_id,
    resolve_metro_ids,
    search_hh_web,
)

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


def test_extract_vacancy_urls_from_text():
    text = (
        "shared https://hh.ru/vacancy/123456?from=share and "
        "https://example.com/x and https://hh.ru/vacancy/123456?from=share"
    )
    assert extract_vacancy_urls(text) == ["https://hh.ru/vacancy/123456?from=share"]


def test_is_vacancy_url():
    assert is_vacancy_url("https://hh.ru/vacancy/1")
    assert is_vacancy_url("https://russia.superjob.ru/vakansii/x.html")
    assert not is_vacancy_url("https://hh.ru/article/1")


def test_browser_fallback_used_for_thin_html(monkeypatch):
    thin = '<html><body><h1 data-qa="vacancy-title">JS Vacancy</h1></body></html>'
    from src.core import browser_fetch

    monkeypatch.setattr(browser_fetch, "fetch_html", lambda url, **kwargs: HH_HTML)
    record = fetch_vacancy_from_url(
        "https://hh.ru/vacancy/999", client=_client(thin), browser_fallback=True
    )
    assert record["name"] == "Python Developer"
    assert "FastAPI" in record["description"]


def test_search_hh_web_parses_ids():
    html = (
        '<a href="/vacancy/111">a</a>'
        '<a href="https://hh.ru/vacancy/222?x=1">b</a>'
        '<a href="/vacancy/111">dup</a>'
    )
    urls = search_hh_web("python", client=_client(html))
    assert urls == ["https://hh.ru/vacancy/111", "https://hh.ru/vacancy/222"]


METRO_JSON = {
    "id": "2",
    "name": "СПб",
    "lines": [
        {
            "id": "14",
            "name": "Линия",
            "stations": [
                {"id": "14.190", "name": "Рыбацкое"},
                {"id": "14.191", "name": "Обухово"},
            ],
        }
    ],
}


def test_resolve_metro_ids_by_name_and_id():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=METRO_JSON)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    ids = resolve_metro_ids("2", ["Рыбацкое", "14.191"], client=client)
    assert set(ids) == {"14.190", "14.191"}


def test_search_hh_web_passes_metro():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        return httpx.Response(200, text='<a href="/vacancy/1">x</a>')

    client = httpx.Client(transport=httpx.MockTransport(handler))
    search_hh_web("python", metro=["14.190", "14.191"], client=client)
    assert "metro=14.190" in captured["url"]


AREAS_JSON = [
    {
        "id": "113",
        "name": "Россия",
        "areas": [
            {"id": "2", "name": "Санкт-Петербург", "areas": []},
            {"id": "1", "name": "Москва", "areas": []},
        ],
    }
]


def test_resolve_area_id_by_name_and_code():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=AREAS_JSON)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert resolve_area_id("Санкт-Петербург", client=client) == "2"
    assert resolve_area_id("2", client=client) == "2"
