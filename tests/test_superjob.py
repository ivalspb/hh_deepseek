"""Tests for the SuperJob API client (offline via MockTransport)."""
from __future__ import annotations

import httpx
import pytest

from src.core.superjob_client import SuperJobClient, SuperJobError, normalize_vacancy

SEARCH = {
    "objects": [
        {
            "id": 1,
            "profession": "Backend",
            "firm_name": "ACME",
            "town": {"title": "СПб"},
            "payment_from": 100000,
            "payment_to": 150000,
            "currency": "RUR",
            "link": "https://www.superjob.ru/vakansii/1.html",
            "candidat": "Python",
        }
    ],
    "more": False,
    "total": 1,
}
DETAIL = {"id": 1, "work": "FastAPI", "candidat": "Python"}


def _client() -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        if "/vacancies/1/" in request.url.path:
            return httpx.Response(200, json=DETAIL)
        return httpx.Response(200, json=SEARCH)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_search_and_normalize():
    client = SuperJobClient("app", http_client=_client())
    items = client.search_vacancies("python", count=10)
    assert items[0]["profession"] == "Backend"
    details = client.get_vacancy(1)
    record = normalize_vacancy(items[0], details)
    assert record["vacancy_id"] == "sj:1"
    assert record["name"] == "Backend"
    assert record["employer"] == "ACME"
    assert record["area"] == "СПб"
    assert "₽" in record["salary"]
    assert "FastAPI" in record["description"]


def test_http_error_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"error": {"code": 403, "message": "bad app"}})

    client = SuperJobClient("app", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(SuperJobError):
        client.search_vacancies("x")
