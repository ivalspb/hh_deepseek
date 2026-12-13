"""Temporary local HTTP server used to capture the hh.ru OAuth redirect."""
from __future__ import annotations

import queue
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse


class OAuthError(Exception):
    """Base OAuth flow error."""


class OAuthDenied(OAuthError):
    """User denied access or hh.ru returned an error."""


class OAuthTimeout(OAuthError):
    """No redirect received before the timeout."""


class OAuthServerError(OAuthError):
    """Could not bind the local callback port."""


_SUCCESS_HTML = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<title>HH Auto Agent</title></head>
<body style="font-family:Segoe UI,Arial,sans-serif;background:#f6f7fb;margin:0">
<div style="max-width:560px;margin:80px auto;background:#fff;border-radius:14px;
padding:36px;box-shadow:0 10px 30px rgba(0,0,0,.08);text-align:center">
<h1 style="color:#d6001c;margin-top:0">Готово!</h1>
<p style="font-size:17px">Авторизация hh.ru получена.</p>
<p style="color:#555">Вернитесь в приложение — можно закрыть эту вкладку.</p>
</div></body></html>"""


def _error_html(message: str) -> str:
    safe = (
        message.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<title>HH Auto Agent</title></head>
<body style="font-family:Segoe UI,Arial,sans-serif;background:#f6f7fb;margin:0">
<div style="max-width:560px;margin:80px auto;background:#fff;border-radius:14px;
padding:36px;box-shadow:0 10px 30px rgba(0,0,0,.08);text-align:center">
<h1 style="color:#c62828;margin-top:0">Ошибка авторизации</h1>
<p>{safe}</p><p style="color:#555">Вернитесь в приложение и попробуйте снова.</p>
</div></body></html>"""


class OAuthCallbackServer:
    """Runs ``http://127.0.0.1:<port><path>`` until one OAuth redirect arrives."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 8989,
        path: str = "/callback",
        timeout: float = 180.0,
    ) -> None:
        self.host = host
        self.port = port
        self.path = path
        self.timeout = timeout
        self._queue: "queue.Queue[dict[str, Any]]" = queue.Queue()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._server is not None:
            return
        try:
            self._server = ThreadingHTTPServer((self.host, self.port), _make_handler(self))
        except OSError as exc:
            raise OAuthServerError(
                f"Не удалось занять порт {self.port}: {exc}. "
                "Закройте приложение, использующее этот порт, и повторите."
            ) from exc
        self._thread = threading.Thread(
            target=self._server.serve_forever, name="oauth-callback", daemon=True
        )
        self._thread.start()

    def wait(self, expected_state: str | None = None, timeout: float | None = None) -> str:
        deadline = time.monotonic() + (timeout if timeout is not None else self.timeout)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise OAuthTimeout(
                    "Не дождались ответа от hh.ru за отведённое время. "
                    "Проверьте, что браузер открылся, и повторите авторизацию."
                )
            try:
                payload = self._queue.get(timeout=min(remaining, 1.0))
            except queue.Empty:
                continue
            error = payload.get("error")
            if error:
                description = payload.get("error_description") or error
                raise OAuthDenied(f"hh.ru отклонил авторизацию: {description}")
            if expected_state and payload.get("state") != expected_state:
                raise OAuthError("Параметр state не совпал — запрос мог быть подменён.")
            code = payload.get("code")
            if not code:
                raise OAuthError("hh.ru не вернул authorization code.")
            return str(code)

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
            except Exception:
                pass
            try:
                self._server.server_close()
            except Exception:
                pass
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=3)
            self._thread = None


def _make_handler(owner: OAuthCallbackServer) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "HHAutoAgentOAuth/1.0"

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path != owner.path:
                self._respond(404, _error_html("Неизвестный путь callback."))
                return
            params = parse_qs(parsed.query)
            payload = {key: values[0] for key, values in params.items() if values}
            owner._queue.put(payload)
            if payload.get("error"):
                message = payload.get("error_description") or payload["error"]
                self._respond(400, _error_html(message))
            else:
                self._respond(200, _SUCCESS_HTML)

        def _respond(self, status: int, html: str) -> None:
            body = html.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt: str, *args: Any) -> None:  # silence default stderr
            return

    return Handler
