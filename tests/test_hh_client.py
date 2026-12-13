from __future__ import annotations

import httpx

from src.core.hh_client import HHClient, HHApiError


def test_exchange_code_and_headers():
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path == "/token":
            assert b"grant_type=authorization_code" in request.content
            return httpx.Response(
                200,
                json={
                    "access_token": "new-access",
                    "refresh_token": "new-refresh",
                    "expires_in": 3600,
                    "token_type": "bearer",
                },
            )
        raise AssertionError(f"unexpected path {request.url.path}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = HHClient("client-id", "client-secret", http_client=http)
    token = client.exchange_code("code", "http://localhost:8989/callback")
    assert token.access_token == "new-access"
    assert client.access_token == "new-access"
    assert client.refresh_token == "new-refresh"
    assert client.token_expires_at > 0
    assert calls[0].headers["User-Agent"].startswith("HHAutoAgent")


def test_search_repeats_area_and_sends_auth():
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"items": [{"id": "1"}]})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = HHClient("cid", "secret", access_token="token", http_client=http)
    result = client.search_vacancies(
        {"text": "python", "area": ["1", "2"], "per_page": 20, "page": 1}
    )
    assert result["items"][0]["id"] == "1"
    request = calls[0]
    assert request.headers["Authorization"] == "Bearer token"
    assert request.headers["HH-User-Agent"].startswith("HHAutoAgent")
    assert request.url.params.get_list("area") == ["1", "2"]
    assert request.url.params["text"] == "python"


def test_apply_posts_form():
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = request.content.decode()
        return httpx.Response(201, json={"id": "negotiation"})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = HHClient("cid", "secret", access_token="token", http_client=http)
    client.apply("vac1", "resume1", "Hello")
    assert "vacancy_id=vac1" in captured["body"]
    assert "resume_id=resume1" in captured["body"]
    assert "message=Hello" in captured["body"]


def test_401_triggers_refresh_and_retry():
    state = {"vacancies": 0, "refresh": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/vacancies":
            state["vacancies"] += 1
            if state["vacancies"] == 1:
                return httpx.Response(401, json={"error_description": "token expired"})
            return httpx.Response(200, json={"items": [{"id": "2"}]})
        if request.url.path == "/token":
            state["refresh"] += 1
            assert b"grant_type=refresh_token" in request.content
            return httpx.Response(
                200,
                json={
                    "access_token": "fresh",
                    "refresh_token": "r2",
                    "expires_in": 3600,
                },
            )
        raise AssertionError(request.url.path)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = HHClient(
        "cid",
        "secret",
        access_token="old",
        refresh_token="r1",
        http_client=http,
    )
    payload = client.search_vacancies({"text": "x"})
    assert payload["items"][0]["id"] == "2"
    assert state == {"vacancies": 2, "refresh": 1}
    assert client.access_token == "fresh"
    assert client.refresh_token == "r2"


def test_error_includes_description():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"error_description": "no access"})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = HHClient("cid", "secret", access_token="token", http_client=http)
    try:
        client.me()
    except HHApiError as exc:
        assert exc.status_code == 403
        assert "no access" in str(exc)
    else:
        raise AssertionError("expected HHApiError")
