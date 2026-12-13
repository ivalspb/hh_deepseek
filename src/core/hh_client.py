"""hh.ru API client: OAuth (authorization code + refresh) and vacancies."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

logger = logging.getLogger(__name__)

API_BASE = "https://api.hh.ru"
AUTHORIZE_URL = "https://hh.ru/oauth/authorize"
DEFAULT_USER_AGENT = "HHAutoAgent/1.0 (open-source desktop client)"
TOKEN_LEEWAY_SECONDS = 120


class HHApiError(Exception):
    def __init__(self, status_code: int | None, message: str, payload: Any = None) -> None:
        self.status_code = status_code
        self.message = message
        self.payload = payload
        prefix = f"hh.ru API {status_code}: " if status_code else "hh.ru API: "
        super().__init__(prefix + message)


@dataclass
class TokenInfo:
    access_token: str
    refresh_token: str | None
    expires_in: int
    token_type: str = "bearer"

    def expires_at(self, now: float | None = None) -> int:
        return int((now if now is not None else time.time()) + max(0, int(self.expires_in)))


def _error_message(response: httpx.Response) -> tuple[str, Any]:
    payload: Any
    try:
        payload = response.json()
    except ValueError:
        return (response.text or response.reason_phrase)[:500], None
    if isinstance(payload, dict):
        for key in ("error_description", "description", "error", "message"):
            value = payload.get(key)
            if value:
                return str(value), payload
        errors = payload.get("errors")
        if isinstance(errors, list) and errors:
            parts = []
            for item in errors:
                if isinstance(item, dict):
                    parts.append(str(item.get("value") or item.get("type") or item))
                else:
                    parts.append(str(item))
            return "; ".join(parts), payload
    return str(payload)[:500], payload


class HHClient:
    def __init__(
        self,
        client_id: str,
        client_secret: str,
        *,
        access_token: str | None = None,
        refresh_token: str | None = None,
        token_expires_at: int = 0,
        user_agent: str = DEFAULT_USER_AGENT,
        api_base: str = API_BASE,
        http_client: httpx.Client | None = None,
        timeout: float = 25.0,
    ) -> None:
        self.client_id = (client_id or "").strip()
        self.client_secret = (client_secret or "").strip()
        self.access_token = access_token or None
        self.refresh_token = refresh_token or None
        self.token_expires_at = int(token_expires_at or 0)
        self.user_agent = (user_agent or DEFAULT_USER_AGENT).strip() or DEFAULT_USER_AGENT
        self.api_base = api_base.rstrip("/")
        self._own_http = http_client is None
        self._http = http_client or httpx.Client(
            timeout=httpx.Timeout(timeout, connect=10.0),
            follow_redirects=True,
        )

    # ------------------------------------------------------------------ OAuth
    def build_authorize_url(self, state: str, redirect_uri: str) -> str:
        query = urlencode(
            {
                "response_type": "code",
                "client_id": self.client_id,
                "redirect_uri": redirect_uri,
                "state": state,
            }
        )
        return f"{AUTHORIZE_URL}?{query}"

    def _token_request(self, data: dict[str, str]) -> TokenInfo:
        headers = {
            "User-Agent": self.user_agent,
            "Content-Type": "application/x-www-form-urlencoded",
        }
        try:
            response = self._http.post(
                f"{self.api_base}/token",
                data=data,
                headers=headers,
                timeout=httpx.Timeout(30.0, connect=10.0),
            )
        except httpx.HTTPError as exc:
            raise HHApiError(None, f"Сетевая ошибка при получении токена: {exc}") from exc
        if response.status_code >= 400:
            message, payload = _error_message(response)
            raise HHApiError(response.status_code, message, payload)
        try:
            payload = response.json()
        except ValueError as exc:
            raise HHApiError(response.status_code, "Некорректный JSON в ответе токена") from exc
        token = payload.get("access_token") if isinstance(payload, dict) else None
        if not token:
            raise HHApiError(response.status_code, "hh.ru не вернул access_token", payload)
        return TokenInfo(
            access_token=str(token),
            refresh_token=payload.get("refresh_token"),
            expires_in=int(payload.get("expires_in") or 0),
            token_type=str(payload.get("token_type") or "bearer"),
        )

    def exchange_code(self, code: str, redirect_uri: str) -> TokenInfo:
        token = self._token_request(
            {
                "grant_type": "authorization_code",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "code": code,
                "redirect_uri": redirect_uri,
            }
        )
        self._apply_token(token)
        logger.info("hh.ru: получен новый access_token (истекает через %s c)", token.expires_in)
        return token

    def refresh(self) -> TokenInfo:
        if not self.refresh_token:
            raise HHApiError(
                401,
                "Refresh token отсутствует. Пройдите авторизацию hh.ru в мастере настроек.",
            )
        token = self._token_request(
            {
                "grant_type": "refresh_token",
                "refresh_token": self.refresh_token,
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            }
        )
        self._apply_token(token)
        logger.info("hh.ru: access_token обновлён по refresh_token")
        return token

    def _apply_token(self, token: TokenInfo) -> None:
        self.access_token = token.access_token
        if token.refresh_token:
            self.refresh_token = token.refresh_token
        self.token_expires_at = token.expires_at()

    def ensure_token(self) -> str:
        if self.access_token and (
            self.token_expires_at == 0
            or self.token_expires_at - time.time() > TOKEN_LEEWAY_SECONDS
        ):
            return self.access_token
        if self.refresh_token:
            return self.refresh().access_token
        if self.access_token:
            return self.access_token
        raise HHApiError(
            401,
            "Нет access_token. Пройдите авторизацию hh.ru в мастере настроек.",
        )

    # ------------------------------------------------------------------ HTTP core
    def _headers(self, auth: bool) -> dict[str, str]:
        headers = {
            "User-Agent": self.user_agent,
            "HH-User-Agent": self.user_agent,
            "Accept": "application/json",
        }
        if auth:
            if not self.access_token:
                raise HHApiError(401, "Нет access_token для защищённого запроса.")
            headers["Authorization"] = f"Bearer {self.access_token}"
        return headers

    def _request(
        self,
        method: str,
        path: str,
        *,
        auth: bool = True,
        params: Any = None,
        data: Any = None,
    ) -> httpx.Response:
        url = path if path.startswith("http") else f"{self.api_base}{path}"
        refreshed = False
        for attempt in range(2):
            try:
                response = self._http.request(
                    method,
                    url,
                    headers=self._headers(auth),
                    params=params,
                    data=data,
                    timeout=httpx.Timeout(30.0, connect=10.0),
                )
            except httpx.TimeoutException as exc:
                raise HHApiError(None, f"Таймаут запроса к hh.ru: {exc}") from exc
            except httpx.HTTPError as exc:
                raise HHApiError(None, f"Сетевая ошибка hh.ru: {exc}") from exc

            if response.status_code == 401 and auth and not refreshed:
                logger.info("hh.ru вернул 401 — пробую обновить токен")
                self.refresh()
                refreshed = True
                continue
            if response.status_code >= 400:
                message, payload = _error_message(response)
                raise HHApiError(response.status_code, message, payload)
            return response
        raise HHApiError(401, "Не удалось авторизоваться после обновления токена.")

    # ------------------------------------------------------------------ API methods
    def me(self) -> dict[str, Any]:
        return self._request("GET", "/me").json()

    def my_resumes(self) -> list[dict[str, Any]]:
        payload = self._request("GET", "/resumes/mine").json()
        items = payload.get("items") if isinstance(payload, dict) else None
        return [item for item in items or [] if isinstance(item, dict)]

    def search_vacancies(self, params: dict[str, Any] | None = None) -> dict[str, Any]:
        query: list[tuple[str, Any]] = []
        for key, value in (params or {}).items():
            if value is None or value == "" or value == []:
                continue
            if isinstance(value, (list, tuple, set)):
                for item in value:
                    query.append((key, item))
            else:
                query.append((key, value))
        return self._request("GET", "/vacancies", params=query).json()

    def get_vacancy(self, vacancy_id: str) -> dict[str, Any]:
        return self._request("GET", f"/vacancies/{vacancy_id}").json()

    def apply(self, vacancy_id: str, resume_id: str, message: str) -> dict[str, Any]:
        payload = {
            "vacancy_id": str(vacancy_id),
            "resume_id": str(resume_id),
            "message": message,
        }
        response = self._request("POST", "/negotiations", data=payload)
        try:
            data = response.json()
        except ValueError:
            data = {}
        return data if isinstance(data, dict) else {}

    def close(self) -> None:
        if self._own_http:
            self._http.close()

    def __enter__(self) -> "HHClient":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()
