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


def _parse_html(html: str, url: str) -> dict[str, str]:
    tree = lxml_html.fromstring(html)
    host = urlparse(url).netloc.lower()
    if "hh.ru" in host or "headhunter" in host or host.endswith("hh.kz"):
        return _parse_hh(tree, url)
    return _parse_generic(tree, url)


def _finalize(record: dict[str, str], url: str) -> dict[str, str]:
    record["name"] = _clean(record.get("name"))
    record["employer"] = _clean(record.get("employer"))
    record["area"] = _clean(record.get("area"))
    record["salary"] = _clean(record.get("salary"))
    record["description"] = _clean(record.get("description")) or record["name"]
    record["url"] = url
    record["source"] = urlparse(url).netloc.lower()
    record["vacancy_id"] = vacancy_id_from_url(url)
    return record


def _fetch_html_http(url: str, timeout: float, client: httpx.Client | None) -> str:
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
    return response.text


def fetch_vacancy_from_url(
    url: str,
    *,
    timeout: float = 30.0,
    client: httpx.Client | None = None,
    browser_fallback: bool = False,
) -> dict[str, str]:
    """Fetch and parse a vacancy page. Raises :class:`VacancyImportError`.

    Set ``browser_fallback=True`` to retry JS-heavy pages with Playwright
    (uses the installed Edge/Chrome, no Chromium download required).
    """
    url = (url or "").strip()
    if not url:
        raise VacancyImportError("Пустая ссылка на вакансию.")
    if not re.match(r"^https?://", url, re.IGNORECASE):
        url = "https://" + url

    html = _fetch_html_http(url, timeout, client)
    record = _parse_html(html, url)

    if browser_fallback and (
        not _clean(record.get("name")) or len(_clean(record.get("description"))) < 40
    ):
        try:
            from src.core import browser_fetch

            candidate = _parse_html(browser_fetch.fetch_html(url), url)
            if len(_clean(candidate.get("description"))) > len(
                _clean(record.get("description"))
            ) or (not _clean(record.get("name")) and _clean(candidate.get("name"))):
                record = candidate
        except Exception:
            pass

    if not _clean(record.get("name")):
        raise VacancyImportError("Не удалось извлечь название вакансии со страницы.")
    return _finalize(record, url)


def vacancy_id_from_url(url: str) -> str:
    return _vacancy_id(url)


_VACANCY_HOSTS = (
    "hh.ru",
    "hh.kz",
    "headhunter",
    "superjob.ru",
    "career.habr.com",
    "rabota.ru",
    "zarplata.ru",
)
_VACANCY_PATH_HINTS = ("/vacancy/", "/vakansii/", "/vakansiya/", "/job/", "/jobs/")
_URL_RE = re.compile(r"https?://[^\s<>\"'\)\]]+", re.IGNORECASE)


def is_vacancy_url(url: str) -> bool:
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if not any(marker in host for marker in _VACANCY_HOSTS):
        return False
    path = parsed.path.lower()
    return any(hint in path for hint in _VACANCY_PATH_HINTS)


def extract_vacancy_urls(text: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for match in _URL_RE.findall(text or ""):
        url = match.rstrip(".,;:!?»\"'")
        if url in seen or not is_vacancy_url(url):
            continue
        seen.add(url)
        found.append(url)
    return found


def search_hh_web(
    text: str,
    *,
    area: list[str] | str | None = None,
    page: int = 0,
    experience: str = "",
    schedule: str = "",
    salary: int | None = None,
    only_with_salary: bool = False,
    order_by: str = "publication_time",
    metro: list[str] | str | None = None,
    client: httpx.Client | None = None,
    timeout: float = 30.0,
) -> list[str]:
    """Return vacancy URLs from the public hh.ru web search page.

    The JSON API (api.hh.ru/vacancies) is gated (403/bad_user_agent for many
    clients), but the website's search page is server-rendered and open.
    """
    params: dict[str, object] = {"text": text or "", "page": max(0, int(page))}
    if area:
        params["area"] = area
    if order_by:
        params["order_by"] = order_by
    if experience:
        params["experience"] = experience
    if schedule:
        params["schedule"] = schedule
    if salary:
        params["salary"] = int(salary)
    if only_with_salary:
        params["only_with_salary"] = "true"
    if metro:
        params["metro"] = metro

    owns_client = client is None
    http = client or httpx.Client(timeout=timeout, follow_redirects=True)
    try:
        response = http.get("https://hh.ru/search/vacancy", params=params, headers=HEADERS)
    except httpx.HTTPError as exc:
        raise VacancyImportError(f"Сетевая ошибка hh.ru: {exc}") from exc
    finally:
        if owns_client:
            http.close()
    if response.status_code >= 400:
        raise VacancyImportError(f"hh.ru вернул HTTP {response.status_code}")

    ordered: list[str] = []
    seen: set[str] = set()
    for match in re.finditer(r"/vacancy/(\d+)", response.text):
        vacancy_id = match.group(1)
        if vacancy_id in seen:
            continue
        seen.add(vacancy_id)
        ordered.append(f"https://hh.ru/vacancy/{vacancy_id}")
    return ordered


_ID_RE = re.compile(r"^\d+(?:\.\d+)?$")


def fetch_metro_stations(
    area_id: str,
    *,
    client: httpx.Client | None = None,
    timeout: float = 20.0,
) -> list[dict[str, str]]:
    """Return metro stations for a city area id (e.g. ``2`` for Saint Petersburg)."""
    area_id = str(area_id or "").strip()
    if not area_id:
        raise VacancyImportError("Не задан город (area) для фильтра метро.")
    owns_client = client is None
    http = client or httpx.Client(timeout=timeout, follow_redirects=True)
    try:
        response = http.get(f"https://api.hh.ru/metro/{area_id}", headers=HEADERS)
    except httpx.HTTPError as exc:
        raise VacancyImportError(f"Сетевая ошибка справочника метро: {exc}") from exc
    finally:
        if owns_client:
            http.close()
    if response.status_code >= 400:
        raise VacancyImportError(f"Справочник метро HTTP {response.status_code}")
    try:
        data = response.json()
    except ValueError as exc:
        raise VacancyImportError("Справочник метро: некорректный JSON.") from exc
    stations: list[dict[str, str]] = []
    for line in (data.get("lines") or []) if isinstance(data, dict) else []:
        line_name = str(line.get("name") or "")
        for station in line.get("stations") or []:
            station_id = str(station.get("id") or "").strip()
            if station_id:
                stations.append(
                    {
                        "id": station_id,
                        "name": str(station.get("name") or "").strip(),
                        "line": line_name,
                    }
                )
    return stations


def resolve_metro_ids(
    area_id: str,
    selectors: list[str] | None,
    *,
    client: httpx.Client | None = None,
) -> list[str]:
    """Turn station names (or explicit ``"14.190"`` ids) into hh metro ids."""
    values = [str(item).strip() for item in (selectors or []) if str(item).strip()]
    ids = [value for value in values if _ID_RE.match(value)]
    names = [value for value in values if not _ID_RE.match(value)]
    if names:
        stations = fetch_metro_stations(area_id, client=client)
        for name in names:
            key = name.casefold()
            for station in stations:
                if key in station["name"].casefold():
                    ids.append(station["id"])
                    break
    ordered: list[str] = []
    seen: set[str] = set()
    for station_id in ids:
        if station_id in seen:
            continue
        seen.add(station_id)
        ordered.append(station_id)
    return ordered


def _walk_areas_exact(nodes, key: str) -> str:
    for node in nodes or []:
        if not isinstance(node, dict):
            continue
        if str(node.get("name") or "").casefold() == key:
            return str(node.get("id") or "")
        found = _walk_areas_exact(node.get("areas") or [], key)
        if found:
            return found
    return ""


def _walk_areas_contains(nodes, key: str) -> str:
    for node in nodes or []:
        if not isinstance(node, dict):
            continue
        name = str(node.get("name") or "").casefold()
        if key and key in name:
            return str(node.get("id") or "")
        found = _walk_areas_contains(node.get("areas") or [], key)
        if found:
            return found
    return ""


def resolve_area_id(
    value: str,
    *,
    client: httpx.Client | None = None,
    timeout: float = 20.0,
) -> str:
    """Turn a city/region name (or numeric id) into an hh area id via /areas."""
    value = str(value or "").strip()
    if not value:
        return ""
    if value.isdigit():
        return value
    owns_client = client is None
    http = client or httpx.Client(timeout=timeout, follow_redirects=True)
    try:
        response = http.get("https://api.hh.ru/areas", headers=HEADERS)
    except httpx.HTTPError as exc:
        raise VacancyImportError(f"Сетевая ошибка справочника регионов: {exc}") from exc
    finally:
        if owns_client:
            http.close()
    if response.status_code >= 400:
        raise VacancyImportError(f"Справочник регионов HTTP {response.status_code}")
    try:
        data = response.json()
    except ValueError as exc:
        raise VacancyImportError("Справочник регионов: некорректный JSON.") from exc
    key = value.casefold()
    return _walk_areas_exact(data, key) or _walk_areas_contains(data, key)
