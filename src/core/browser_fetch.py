"""Optional Playwright-based HTML fetching.

Uses the browser already installed on the machine (Edge by default) via the
``channel`` option, so no Chromium download is required. Only needed for
heavy-JS pages; most vacancy pages are server-rendered and parsed over HTTP.
"""
from __future__ import annotations

DEFAULT_CHANNEL = "msedge"
DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


class BrowserFetchError(Exception):
    pass


def playwright_available() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
    except Exception:
        return False
    return True


def fetch_html(
    url: str,
    *,
    channel: str = DEFAULT_CHANNEL,
    timeout_ms: int = 30000,
    wait_ms: int = 1500,
) -> str:
    """Return the fully rendered HTML of ``url`` using Playwright + Edge/Chrome."""
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # pragma: no cover - optional dependency
        raise BrowserFetchError(
            "Playwright не установлен. Выполните: pip install playwright "
            "(браузер Edge уже есть в Windows)."
        ) from exc
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel=channel, headless=True)
            try:
                page = browser.new_page(user_agent=DEFAULT_UA)
                page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                page.wait_for_timeout(wait_ms)
                return page.content()
            finally:
                browser.close()
    except BrowserFetchError:
        raise
    except Exception as exc:
        raise BrowserFetchError(f"Playwright не смог открыть {url}: {exc}") from exc
