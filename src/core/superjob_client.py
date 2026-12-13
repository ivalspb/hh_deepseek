"""SuperJob API client (vacancy search) — a second source next to hh.ru.

SuperJob exposes an applicant-facing API (OAuth 2.0). Searching vacancies only
needs the application secret key sent in the ``X-Api-App-Id`` header; end-user
actions (responses) additionally require a user token which is not covered here.
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

BASE_URL = "https://api.superjob.ru/2.0"
DEFAULT_UA = "HHAutoAgent/1.0 (open-source desktop client)"
_CURRENCY = {"RUR": "₽", "RUB": "₽", "USD": "$", "EUR": "€"}


class SuperJobError(Exception):
    pass


def _salary_of(item: dict[str, Any]) -> str:
    code = str(item.get("currency") or "").upper()
    symbol = _CURRENCY.get(code, code)
    low = item.get("payment_from")
    high = item.get("payment_to")
    if low and high:
        return f"{low}–{high} {symbol}".strip()
    if low:
        return f"от {low} {symbol}".strip()
    if high:
        return f"до {high} {symbol}".strip()
    return ""


def normalize_vacancy(
    item: dict[str, Any], details: dict[str, Any] | None = None
) -> dict[str, str]:
    source: dict[str, Any] = {**(item or {}), **(details or {})}
    town = source.get("town") or {}
    area = town.get("title") if isinstance(town, dict) else town
    vacancy_id = str(item.get("id") or source.get("id") or "")
    parts = [
        str(source[key]).strip()
        for key in ("candidat", "work")
        if isinstance(source.get(key), str) and source.get(key).strip()
    ]
    return {
        "vacancy_id": f"sj:{vacancy_id}",
        "name": str(source.get("profession") or source.get("name") or "").strip(),
        "employer": str(source.get("firm_name") or "").strip(),
        "area": str(area or "").strip(),
        "salary": _salary_of(source),
        "url": str(
            source.get("link") or f"https://www.superjob.ru/vakansii/{vacancy_id}.html"
        ),
        "description": "\n".join(parts),
        "source": "superjob",
    }


class SuperJobClient:
    def __init__(
        self,
        app_id: str,
        *,
        base_url: str = BASE_URL,
        user_agent: str = DEFAULT_UA,
        timeout: float = 25.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        if not (app_id or "").strip():
            raise SuperJobError("Не задан SuperJob App ID (X-Api-App-Id).")
        self.app_id = app_id.strip()
        self.base_url = base_url.rstrip("/")
        self.user_agent = user_agent
        self._own = http_client is None
        self._http = http_client or httpx.Client(
            timeout=httpx.Timeout(timeout, connect=10.0), follow_redirects=True
        )

    def _headers(self) -> dict[str, str]:
        return {
            "X-Api-App-Id": self.app_id,
            "User-Agent": self.user_agent,
            "Accept": "application/json",
        }

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        try:
            response = self._http.get(
                f"{self.base_url}{path}", params=params, headers=self._headers()
            )
        except httpx.HTTPError as exc:
            raise SuperJobError(f"Сетевая ошибка SuperJob: {exc}") from exc
        if response.status_code >= 400:
            message = response.text[:300]
            try:
                data = response.json()
                error = data.get("error") if isinstance(data, dict) else None
                if isinstance(error, dict) and error.get("message"):
                    message = str(error["message"])
            except ValueError:
                pass
            raise SuperJobError(f"SuperJob API {response.status_code}: {message}")
        try:
            return response.json()
        except ValueError as exc:
            raise SuperJobError("SuperJob вернул некорректный JSON.") from exc

    def search_vacancies(
        self,
        keyword: str,
        *,
        count: int = 20,
        page: int = 0,
        town: str | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "keyword": keyword or "",
            "count": max(1, min(100, int(count))),
            "page": max(0, int(page)),
        }
        if town:
            params["town"] = town
        data = self._get("/vacancies/", params)
        objects = data.get("objects") if isinstance(data, dict) else None
        return [item for item in objects or [] if isinstance(item, dict)]

    def get_vacancy(self, vacancy_id: str) -> dict[str, Any]:
        data = self._get(f"/vacancies/{vacancy_id}/")
        return data if isinstance(data, dict) else {}

    def close(self) -> None:
        if self._own:
            self._http.close()

    def __enter__(self) -> "SuperJobClient":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()
