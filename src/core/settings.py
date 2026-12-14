"""User settings stored as JSON in %APPDATA%/HHAutoAgent/config.json.

Secrets are never written here: they live in the OS credential manager
(see ``src.core.secrets``). This module only knows non-sensitive values.
"""
from __future__ import annotations

import copy
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any, Iterable

from src.core import paths

logger = logging.getLogger(__name__)

DEFAULT_CONFIG: dict[str, Any] = {
    "version": 1,
    "hh": {
        "client_id": "",
        "redirect_uri": "http://localhost:8989/callback",
        "user_agent": "HHAutoAgent/1.0 (open-source desktop client)",
        "resume_id": "",
        "resume_title": "",
        "token_expires_at": 0,
    },
    "deepseek": {
        "base_url": "https://api.deepseek.com",
        "model": "deepseek-chat",
        "relevance_threshold": 6,
        "temperature": 0.4,
        "max_tokens": 1600,
        # Empty system_prompt means "use the built-in default"
        # (src.core.deepseek_client.SYSTEM_PROMPT).
        "system_prompt": "",
        "extra_instructions": "",
    },
    "mail": {
        "provider": "mail.ru",
        "email": "",
        "mode": "confirm",
        "smtp_host": "smtp.mail.ru",
        "smtp_port": 465,
        "smtp_ssl": True,
        "imap_host": "imap.mail.ru",
        "imap_port": 993,
        "imap_folder": "INBOX",
        "poll_days": 10,
    },
    "search": {
        "text": "",
        "area": [],
        "salary": None,
        "only_with_salary": False,
        "experience": "",
        "schedule": "",
        "stop_words_title": [],
        "stop_words_description": [],
        "per_page": 20,
        "pages": 2,
        "max_per_run": 10,
        "order_by": "publication_time",
        # Metro filter for the web search: station names (or "14.190" ids) and
        # the numeric city area id used to resolve them (e.g. "2" for SPb).
        "metro": [],
        "metro_area": "",
        # "web" parses the public hh.ru search page (works without the JSON API);
        # "api" uses api.hh.ru/vacancies (often blocked / bad_user_agent).
        "source": "web",
    },
    "resume": {
        "base_text": "",
        "source_file": "",
    },
    "scheduler": {
        "enabled": False,
        "interval_minutes": 60,
        "task_name": "HHAutoAgent",
    },
    "runtime": {
        "auto_delay_min": 15,
        "auto_delay_max": 45,
    },
    "import": {
        "email_links": True,
        "browser_fallback": True,
    },
    "superjob": {
        "enabled": False,
        "app_id": "",
        "count": 10,
        "pages": 1,
        "town": "",
    },
}

MODES = ("auto", "confirm")


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


class Config(dict):
    """Dictionary with dotted access helpers for nested settings."""

    def get_in(self, dotted: str, default: Any = None) -> Any:
        node: Any = self
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set_in(self, dotted: str, value: Any) -> None:
        parts = dotted.split(".")
        node = self
        for part in parts[:-1]:
            child = node.get(part)
            if not isinstance(child, dict):
                child = {}
                node[part] = child
            node = child
        node[parts[-1]] = value


def load_config(path: Path | None = None) -> Config:
    path = Path(path) if path else paths.config_path()
    data: dict[str, Any] = {}
    if path.exists():
        try:
            with path.open("r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                data = loaded
            else:
                logger.warning("config.json не является объектом — использую значения по умолчанию")
        except (OSError, ValueError) as exc:
            logger.warning("Не удалось прочитать %s: %s. Использую настройки по умолчанию", path, exc)
    merged = _deep_merge(DEFAULT_CONFIG, data)
    return Config(merged)


def save_config(config: dict[str, Any], path: Path | None = None) -> None:
    """Atomically write settings so a crash never leaves broken JSON."""
    path = Path(path) if path else paths.config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="config-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(config, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def parse_list(value: str | Iterable[str] | None) -> list[str]:
    """Split user input ("Python, remote; SQL") into a clean list."""
    if value is None:
        return []
    if isinstance(value, str):
        raw = value.replace(";", ",").replace("\n", ",").split(",")
    else:
        raw = list(value)
    result: list[str] = []
    seen: set[str] = set()
    for item in raw:
        text = str(item).strip()
        key = text.casefold()
        if text and key not in seen:
            seen.add(key)
            result.append(text)
    return result


def parse_area(value: str | Iterable[str] | None) -> list[str]:
    return parse_list(value)


def validate_config(config: dict[str, Any]) -> list[str]:
    """Structural validation; secrets are checked by the worker separately."""
    errors: list[str] = []
    source = str(config.get_in("search.source", "web"))
    if source == "api" and not str(config.get_in("hh.client_id", "")).strip():
        errors.append("Не заполнен hh.ru Client ID (нужен для API-режима).")
    if not str(config.get_in("deepseek.model", "")).strip():
        errors.append("Не выбрана модель DeepSeek.")
    if not str(config.get_in("deepseek.base_url", "")).strip():
        errors.append("Не заполнен DeepSeek base_url.")
    mode = config.get_in("mail.mode", "confirm")
    if mode not in MODES:
        errors.append("Некорректный режим отправки (ожидается auto или confirm).")
    if mode == "confirm" and not str(config.get_in("mail.email", "")).strip():
        errors.append("Для режима подтверждения по почте не заполнен Email.")
    resume_id = str(config.get_in("hh.resume_id", "")).strip()
    base_text = str(config.get_in("resume.base_text", "")).strip()
    resume_title = str(config.get_in("hh.resume_title", "")).strip()
    if source == "api":
        if not resume_id:
            errors.append("Не выбран resume-ID hh.ru (нужен для API-режима).")
    elif not (resume_id or base_text or resume_title):
        errors.append("Не загружено резюме: добавьте текст резюме или выберите resume-ID.")
    try:
        low = int(config.get_in("runtime.auto_delay_min", 15))
        high = int(config.get_in("runtime.auto_delay_max", 45))
        if low < 0 or high < low:
            errors.append("Некорректный диапазон пауз между откликами.")
    except (TypeError, ValueError):
        errors.append("Паузы между откликами должны быть числами.")
    return errors


def is_configured(config: dict[str, Any]) -> bool:
    """Cheap check used to decide whether to show the wizard on first start."""
    source = str(config.get_in("search.source", "web"))
    resume_ok = bool(
        str(config.get_in("hh.resume_id", "")).strip()
        or str(config.get_in("resume.base_text", "")).strip()
        or str(config.get_in("hh.resume_title", "")).strip()
    )
    configured = bool(
        str(config.get_in("deepseek.model", "")).strip()
        and str(config.get_in("mail.email", "")).strip()
        and resume_ok
    )
    if source == "api":
        configured = configured and bool(str(config.get_in("hh.client_id", "")).strip())
    return configured
