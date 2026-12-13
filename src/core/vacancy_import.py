"""Import a vacancy from a public URL (hh.ru and generic pages).

The applicant hh.ru API is closed, but vacancy pages are server-rendered, so a
plain HTTP GET + HTML parse is enough to read the title, employer, location,
salary and description. Playwright is not required for this; it would only be
needed for heavy-JS pages or actions (applying).
"""
from __future__ import annotations

import re
import uuid
from urllib.parse import urlparse

import httpx
from lxml import html as lxml_html

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
HEADERS = {
    "User-Agent": BROWSER_UA,
    "Accept-Language": "ru-RU,ru;q=0.9",
    "Accept": "text/html,application/xhtml+xml",
}


class VacancyImportError(Exception):
    pass


def _clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _first_text(tree, xpaths: list[str]) -> str:
    for xpath in xpaths:
        try:
            nodes = tree.xpath(xpath)
        except Exception:
            continue
        for node in nodes:
            text = _clean(node.text_content() if hasattr(node, "text_content") else str(node))
            if text:
                return text
    return ""


def _meta(tree, name: str) -> str:
    values = tree.xpath(f'//meta[@property="{name}"]/@content') or tree.xpath(
        f'//meta[@name="{name}"]/@content'
    )
    return _clean(values[0]) if values else ""


def _vacancy_id(url: str) -> str:
    match = re.search(r"/vacancy/(\d+)", url)
    if match:
        return match.group(1)
    return uuid.uuid5(uuid.NAMESPACE_URL, url).hex[:16]


def _parse_hh(tree, url: str) -> dict[str, str]:
    description_nodes = tree.xpath('//*[@data-qa="vacancy-description"]')
    description = ""
    if description_nodes:
        description = _clean(description_nodes[0].text_content())
    return {
        "name": _first_text(tree, ['//*[@data-qa="vacancy-title"]', "//h1"]),
        "employer": _first_text(
            tree,
            [
                '//*[@data-qa="vacancy-company-name"]',
                '//*[@data-qa="vacancy-company"]//a',
                '//*[@data-qa="vacancy-company"]',
            ],
        ),
        "area": _first_text(
            tree,
            [
                '//*[@data-qa="vacancy-view-location"]',
                '//*[@data-qa="vacancy-view-raw-address"]',
            ],
        ),
        "salary": _first_text(tree, ['//*[@data-qa="vacancy-salary"]']),
        "description": description or _meta(tree, "description"),
    }


def _parse_generic(tree, url: str) -> dict[str, str]:
    description = _meta(tree, "og:description") or _meta(tree, "description")
    body = _clean(tree.text_content())[:12000]
    if len(body) > len(description):
        description = body
    return {
        "name": _meta(tree, "og:title") or _first_text(tree, ["//title", "//h1"]),
        "employer": "",
        "area": "",
        "salary": "",
        "description": description,
    }


def fetch_vacancy_from_url(
    url: str,
    *,
    timeout: float = 30.0,
    client: httpx.Client | None = None,
) -> dict[str, str]:
    """Fetch and parse a vacancy page. Raises :class:`VacancyImportError`."""
    url = (url or "").strip()
    if not url:
        raise VacancyImportError("Пустая ссылка на вакансию.")
    if not re.match(r"^https?://", url, re.IGNORECASE):
        url = "https://" + url

    owns_client = client is None
    http = client or httpx.Client(timeout=timeout, follow_redirects=True)
    try:
        response = http.get(url, headers=HEADERS)
    except httpx.HTTPError as exc:
        raise VacancyImportError(f"Сетевая ошибка при загрузке {url}: {exc}") from exc
    finally:
        if owns_client:
            http.close()

    if response.status_code >= 400:
        raise VacancyImportError(f"HTTP {response.status_code} при загрузке {url}")

    tree = lxml_html.fromstring(response.text)
    host = urlparse(url).netloc.lower()
    if "hh.ru" in host or "headhunter" in host or host.endswith("hh.kz"):
        record = _parse_hh(tree, url)
    else:
        record = _parse_generic(tree, url)

    if not _clean(record.get("name")):
        raise VacancyImportError("Не удалось извлечь название вакансии со страницы.")

    record["name"] = _clean(record.get("name"))
    record["employer"] = _clean(record.get("employer"))
    record["area"] = _clean(record.get("area"))
    record["salary"] = _clean(record.get("salary"))
    record["description"] = _clean(record.get("description")) or record["name"]
    record["url"] = url
    record["source"] = host
    record["vacancy_id"] = _vacancy_id(url)
    return record
