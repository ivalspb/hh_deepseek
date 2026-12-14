"""Headless worker: search vacancies, generate letters, apply or ask by email."""
from __future__ import annotations

import logging
import random
import secrets as pysecrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from src.core import paths
from src.core import settings as settings_mod
from src.core.deepseek_client import DeepSeekClient, DeepSeekError
from src.core.hh_client import HHApiError, HHClient
from src.core.mail_client import MailClient, MailError, MailSettings
from src.core.secrets import (
    DEEPSEEK_API_KEY,
    HH_ACCESS_TOKEN,
    HH_CLIENT_SECRET,
    HH_REFRESH_TOKEN,
    MAIL_PASSWORD,
    SUPERJOB_APP_ID,
    SecretStore,
)
from src.core.settings import Config, validate_config
from src.core.storage import (
    STATUS_APPLIED,
    STATUS_DECLINED,
    STATUS_FAILED,
    STATUS_QUEUED,
    STATUS_SKIPPED_RELEVANCE,
    STATUS_SKIPPED_STOPWORD,
    Storage,
)
from src.core.textutils import contains_any, salary_text, split_words, strip_html, truncate

logger = logging.getLogger("HHWorker")


class WorkerConfigError(Exception):
    pass


@dataclass
class RunSummary:
    searched: int = 0
    applied: int = 0
    queued: int = 0
    skipped: int = 0
    declined: int = 0
    failed: int = 0
    approvals_processed: int = 0
    imported: int = 0
    errors: list[str] = field(default_factory=list)

    def as_text(self) -> str:
        problem_count = max(self.failed, len(self.errors))
        text = (
            f"Итог: проверено {self.searched}, отправлено откликов {self.applied}, "
            f"ждут подтверждения {self.queued}, пропущено {self.skipped}, "
            f"импортировано {self.imported}, отклонено {self.declined}, "
            f"ошибок {problem_count}."
        )
        if self.errors:
            text += " " + " | ".join(self.errors[:3])
        return text


def build_approval_email(
    name: str,
    employer: str,
    url: str,
    relevance: int,
    cover_letter: str,
    token: str,
) -> str:
    company = f" ({employer})" if employer else ""
    return (
        "Здравствуйте!\n\n"
        f"Агент подготовил материалы для отклика на вакансию «{name}»{company}.\n"
        f"Ссылка: {url}\n"
        f"Оценка релевантности: {relevance}/10\n\n"
        "Сопроводительное письмо:\n"
        "----------------------------------------\n"
        f"{cover_letter}\n"
        "----------------------------------------\n\n"
        "Откликнитесь на вакансию по ссылке выше — отклик отправляется вручную.\n\n"
        f"Код: #{token}\n"
        "Письмо сгенерировано автоматически."
    )


def _is_already_applied(exc: HHApiError) -> bool:
    text = str(exc).casefold()
    return "уже отклик" in text or (
        "already" in text
        and any(word in text for word in ("negotiation", "applied", "response", "vacancy"))
    )


class WorkerRunner:
    def __init__(
        self,
        config: dict[str, Any] | None = None,
        *,
        storage: Storage | None = None,
        secrets: Any | None = None,
        hh: Any | None = None,
        deepseek: Any | None = None,
        mail: Any | None = None,
        sleep: Callable[[float], None] | None = None,
        rng: random.Random | None = None,
        logger_override: logging.Logger | None = None,
        documents_dir: Path | None = None,
    ) -> None:
        if config is None:
            self.config: Config = settings_mod.load_config()
        elif isinstance(config, Config):
            self.config = config
        else:
            self.config = Config(config)
        self.secrets = secrets if secrets is not None else SecretStore()
        self.storage = storage if storage is not None else Storage(paths.db_path())
        self._hh = hh
        self._deepseek = deepseek
        self._mail = mail
        self._sleep = sleep or time.sleep
        self._rng = rng or random.Random()
        self.log = logger_override or logger
        self._sent_attempts = 0
        self.documents_dir = (
            Path(documents_dir)
            if documents_dir is not None
            else paths.app_data_dir() / "documents"
        )

    # ------------------------------------------------------------------ public
    def run_once(self) -> RunSummary:
        summary = RunSummary()
        self.log.info("=== Запуск воркера ===")
        try:
            self._validate()
            self._import_shared_links(summary)
            self._search_superjob(summary)
            if str(self.config.get_in("search.source", "web")) == "web":
                self._search_hh_web(summary)
            else:
                hh = self._hh or self._build_hh()
                if self.config.get_in("mail.mode", "confirm") == "confirm":
                    self._process_approvals(hh, summary)
                self._search_vacancies(hh, summary)
        except WorkerConfigError as exc:
            summary.errors.append(str(exc))
            self.log.error("Конфигурация не готова: %s", exc)
        except Exception as exc:  # network/auth failures must not crash the scheduler
            summary.errors.append(str(exc))
            self.log.exception("Критическая ошибка воркера: %s", exc)
        try:
            self.storage.log_event(
                "ERROR" if summary.errors else "INFO", summary.as_text()
            )
        except Exception:
            pass
        self.log.info(summary.as_text())
        return summary

    def run_forever(self) -> None:
        interval = max(1, int(self.config.get_in("scheduler.interval_minutes", 60)))
        self.log.info("Воркер запущен в цикле: каждые %s мин.", interval)
        while True:
            try:
                self.run_once()
                self._sleep(interval * 60)
            except KeyboardInterrupt:
                self.log.info("Воркер остановлен пользователем.")
                return

    # ------------------------------------------------------------------ setup
    def _validate(self) -> None:
        errors = validate_config(self.config)
        api_mode = str(self.config.get_in("search.source", "web")) == "api"
        if api_mode:
            if not str(self.config.get_in("hh.resume_id", "")).strip():
                errors.append("Не выбран resume-ID hh.ru (нужен для API-режима).")
            if not self.secrets.get(HH_CLIENT_SECRET):
                errors.append("В keyring нет hh.ru Client Secret — нужен для API-режима.")
        else:
            has_resume = bool(
                str(self.config.get_in("resume.base_text", "")).strip()
                or str(self.config.get_in("hh.resume_title", "")).strip()
            )
            if not has_resume:
                errors.append("Не загружен текст резюме (или название) для генерации писем.")
        if not self.secrets.get(DEEPSEEK_API_KEY):
            errors.append("В keyring нет DeepSeek API Key — пройдите мастер настройки.")
        if self.config.get_in("mail.mode", "confirm") == "confirm" and not self.secrets.get(
            MAIL_PASSWORD
        ):
            errors.append("В keyring нет пароля почты — пройдите мастер настройки.")
        if errors:
            raise WorkerConfigError(" ".join(errors))

    def _build_hh(self) -> HHClient:
        client_id = str(self.config.get_in("hh.client_id", "")).strip()
        client_secret = self.secrets.get(HH_CLIENT_SECRET) or ""
        if not client_id or not client_secret:
            raise WorkerConfigError(
                "Не заданы hh.ru Client ID/Secret. Откройте мастер настройки."
            )
        before = (
            self.secrets.get(HH_ACCESS_TOKEN),
            self.secrets.get(HH_REFRESH_TOKEN),
            int(self.config.get_in("hh.token_expires_at", 0) or 0),
        )
        client = HHClient(
            client_id=client_id,
            client_secret=client_secret,
            access_token=before[0],
            refresh_token=before[1],
            token_expires_at=before[2],
            user_agent=str(self.config.get_in("hh.user_agent", "")),
        )
        try:
            client.ensure_token()
        except HHApiError as exc:
            raise WorkerConfigError(
                f"Не удалось авторизоваться в hh.ru: {exc}. "
                "Пройдите авторизацию в мастере настроек."
            ) from exc
        after = (client.access_token, client.refresh_token, client.token_expires_at)
        if after != before:
            if client.access_token:
                self.secrets.set(HH_ACCESS_TOKEN, client.access_token)
            if client.refresh_token:
                self.secrets.set(HH_REFRESH_TOKEN, client.refresh_token)
            self.config.set_in("hh.token_expires_at", client.token_expires_at)
            settings_mod.save_config(self.config)
            self.log.info("Токены hh.ru обновлены и сохранены.")
        return client

    def _build_deepseek(self) -> DeepSeekClient:
        api_key = self.secrets.get(DEEPSEEK_API_KEY) or ""
        if not api_key:
            raise WorkerConfigError(
                "Не задан DeepSeek API Key. Откройте мастер настройки."
            )
        return DeepSeekClient(
            api_key,
            base_url=str(self.config.get_in("deepseek.base_url", "https://api.deepseek.com")),
            model=str(self.config.get_in("deepseek.model", "deepseek-chat")),
            temperature=float(self.config.get_in("deepseek.temperature", 0.4)),
            max_tokens=int(self.config.get_in("deepseek.max_tokens", 1600)),
        )

    def _build_mail(self) -> MailClient:
        password = self.secrets.get(MAIL_PASSWORD) or ""
        return MailClient(MailSettings.from_config(self.config, password))

    def analyze_imported(self, url: str, *, send_email: bool = True) -> dict[str, Any]:
        """Fetch a vacancy by URL, analyse it and (optionally) e-mail materials."""
        from src.core import vacancy_import

        record = vacancy_import.fetch_vacancy_from_url(
            url,
            browser_fallback=bool(self.config.get_in("import.browser_fallback", True)),
        )
        vacancy_id = record["vacancy_id"]
        self.storage.add_vacancy(
            vacancy_id,
            name=record.get("name", ""),
            employer=record.get("employer", ""),
            url=record.get("url", url),
            area=record.get("area", ""),
            salary=record.get("salary", ""),
        )
        vacancy = {
            "name": record.get("name", ""),
            "employer": record.get("employer", ""),
            "area": record.get("area", ""),
            "salary": record.get("salary", ""),
            "description": record.get("description", ""),
            "url": record.get("url", url),
        }
        if self._deepseek is None:
            self._deepseek = self._build_deepseek()
        evaluation = self._deepseek.evaluate_vacancy(
            vacancy,
            resume_text=str(self.config.get_in("resume.base_text", "")),
            resume_title=str(self.config.get_in("hh.resume_title", "")),
            extra_instructions=str(self.config.get_in("deepseek.extra_instructions", "")),
            system_prompt=str(self.config.get_in("deepseek.system_prompt", "")).strip()
            or None,
        )
        self.storage.update_vacancy(
            vacancy_id,
            relevance=evaluation.relevance,
            cover_letter=evaluation.cover_letter,
            resume_tips=evaluation.resume_tips,
            tailored_resume=evaluation.tailored_resume,
            clarifying_questions=evaluation.clarifying_questions,
        )
        error = ""
        try:
            if send_email and self.secrets.get(MAIL_PASSWORD):
                summary = RunSummary()
                self._send_approval(
                    vacancy_id,
                    vacancy["name"],
                    vacancy["employer"],
                    vacancy["url"],
                    evaluation.relevance,
                    evaluation.cover_letter,
                    evaluation.tailored_resume,
                    evaluation.clarifying_questions,
                    summary,
                )
                error = " | ".join(summary.errors)
            else:
                self.storage.set_status(
                    vacancy_id, STATUS_QUEUED, "Ожидает ручного отклика по ссылке"
                )
        except Exception as exc:  # email is optional; analysis is already saved
            error = str(exc)
        return {
            "vacancy_id": vacancy_id,
            "name": vacancy["name"],
            "employer": vacancy["employer"],
            "url": vacancy["url"],
            "relevance": evaluation.relevance,
            "cover_letter": evaluation.cover_letter,
            "tailored_resume": evaluation.tailored_resume,
            "clarifying_questions": evaluation.clarifying_questions,
            "error": error,
        }


    def _import_shared_links(self, summary: RunSummary) -> None:
        """Import vacancy links the user forwarded to their own e-mail."""
        if not self.config.get_in("import.email_links", True):
            return
        if not self.secrets.get(MAIL_PASSWORD):
            return
        from src.core import vacancy_import

        try:
            mail = self._mail or self._build_mail()
            links = mail.fetch_vacancy_links()
        except MailError as exc:
            summary.errors.append(truncate(f"Почта: не удалось проверить ссылки: {exc}", 220))
            return
        except Exception as exc:
            summary.errors.append(truncate(f"Почта: ошибка чтения ссылок: {exc}", 220))
            return
        for item in links:
            url = str(item.get("url") or "").strip()
            if not url:
                continue
            if self.storage.is_seen(vacancy_import.vacancy_id_from_url(url)):
                continue
            try:
                self.analyze_imported(url, send_email=False)
                summary.imported += 1
                self.log.info("Импортирована вакансия из письма: %s", url)
            except Exception as exc:
                summary.errors.append(truncate(f"Импорт {url}: {exc}", 220))

    def _search_superjob(self, summary: RunSummary) -> None:
        if not self.config.get_in("superjob.enabled", False):
            return
        app_id = self.secrets.get(SUPERJOB_APP_ID) or str(
            self.config.get_in("superjob.app_id", "")
        ).strip()
        if not app_id:
            return
        from src.core import superjob_client

        try:
            client = superjob_client.SuperJobClient(app_id)
        except superjob_client.SuperJobError as exc:
            summary.errors.append(truncate(f"SuperJob: {exc}", 220))
            return
        keyword = str(self.config.get_in("search.text", "")).strip()
        count = max(1, min(100, int(self.config.get_in("superjob.count", 10))))
        pages = max(1, min(10, int(self.config.get_in("superjob.pages", 1))))
        max_new = max(1, int(self.config.get_in("search.max_per_run", 10)))
        town = str(self.config.get_in("superjob.town", "")).strip() or None
        processed = 0
        try:
            for page in range(pages):
                if processed >= max_new:
                    break
                try:
                    items = client.search_vacancies(
                        keyword, count=count, page=page, town=town
                    )
                except superjob_client.SuperJobError as exc:
                    summary.errors.append(truncate(f"SuperJob поиск: {exc}", 220))
                    break
                if not items:
                    break
                for item in items:
                    if processed >= max_new:
                        break
                    vacancy_id = f"sj:{item.get('id')}"
                    if self.storage.is_seen(vacancy_id):
                        continue
                    processed += 1
                    try:
                        details = client.get_vacancy(str(item.get("id") or ""))
                    except superjob_client.SuperJobError:
                        details = {}
                    record = superjob_client.normalize_vacancy(item, details)
                    self._process_external(record, summary)
        finally:
            client.close()

    def _process_external(self, record: dict[str, Any], summary: RunSummary) -> None:
        vacancy_id = str(record.get("vacancy_id") or "").strip()
        if not vacancy_id or self.storage.is_seen(vacancy_id):
            return
        if not self.storage.add_vacancy(
            vacancy_id,
            name=record.get("name", ""),
            employer=record.get("employer", ""),
            url=record.get("url", ""),
            area=record.get("area", ""),
            salary=record.get("salary", ""),
        ):
            return
        summary.searched += 1
        vacancy = {
            "name": record.get("name", ""),
            "employer": record.get("employer", ""),
            "area": record.get("area", ""),
            "salary": record.get("salary", ""),
            "description": record.get("description", ""),
            "url": record.get("url", ""),
        }
        if self._deepseek is None:
            self._deepseek = self._build_deepseek()
        try:
            evaluation = self._deepseek.evaluate_vacancy(
                vacancy,
                resume_text=str(self.config.get_in("resume.base_text", "")),
                resume_title=str(self.config.get_in("hh.resume_title", "")),
                extra_instructions=str(
                    self.config.get_in("deepseek.extra_instructions", "")
                ),
                system_prompt=str(self.config.get_in("deepseek.system_prompt", "")).strip()
                or None,
            )
        except Exception as exc:
            self.storage.set_status(vacancy_id, STATUS_FAILED, str(exc)[:1000])
            summary.failed += 1
            summary.errors.append(truncate(f"{vacancy_id}: {exc}", 220))
            return
        self.storage.update_vacancy(
            vacancy_id,
            relevance=evaluation.relevance,
            cover_letter=evaluation.cover_letter,
            resume_tips=evaluation.resume_tips,
            tailored_resume=evaluation.tailored_resume,
            clarifying_questions=evaluation.clarifying_questions,
        )
        threshold = max(0, min(10, int(self.config.get_in("deepseek.relevance_threshold", 6))))
        if evaluation.relevance < threshold:
            self.storage.set_status(
                vacancy_id,
                STATUS_SKIPPED_RELEVANCE,
                f"Релевантность {evaluation.relevance}/10 ниже порога {threshold}",
            )
            summary.skipped += 1
            return
        self._send_approval(
            vacancy_id,
            vacancy["name"],
            vacancy["employer"],
            vacancy["url"],
            evaluation.relevance,
            evaluation.cover_letter,
            evaluation.tailored_resume,
            evaluation.clarifying_questions,
            summary,
        )

    # ------------------------------------------------------------------ approvals
    def _process_approvals(self, hh: Any, summary: RunSummary) -> None:
        pending = self.storage.pending_approvals()
        if not pending:
            return
        mail = self._mail or self._build_mail()
        try:
            replies = mail.fetch_approval_replies()
        except MailError as exc:
            message = f"Не удалось проверить почту на подтверждения: {exc}"
            summary.errors.append(message)
            self.log.error(message)
            return
        by_token = {str(row["token"]): row for row in pending}
        handled: set[str] = set()
        for reply in replies:
            if reply.token in handled:
                continue
            row = by_token.get(reply.token)
            if row is None:
                continue
            handled.add(reply.token)
            vacancy_id = str(row["vacancy_id"])
            summary.approvals_processed += 1
            if reply.approved:
                self.log.info(
                    "Получено подтверждение для «%s» — отправляю отклик",
                    row.get("vacancy_name", vacancy_id),
                )
                if self._apply(hh, vacancy_id, str(row.get("cover_letter") or ""), summary):
                    self.storage.resolve_approval(vacancy_id, "sent", applied=True)
                    self.storage.log_event(
                        "INFO",
                        f"Подтверждено по почте и отправлено: {row.get('vacancy_name', '')}",
                        vacancy_id,
                    )
                else:
                    self.storage.log_event(
                        "ERROR",
                        "Подтверждение получено, но отклик не отправлен; повтор при следующем запуске",
                        vacancy_id,
                    )
            else:
                self.storage.resolve_approval(vacancy_id, "declined")
                self.storage.set_status(
                    vacancy_id, STATUS_DECLINED, "Пользователь отклонил отклик по почте"
                )
                summary.declined += 1
                self.storage.log_event(
                    "INFO",
                    f"Пользователь отклонил: {row.get('vacancy_name', '')}",
                    vacancy_id,
                )
                self.log.info("Пользователь отклонил вакансию %s", vacancy_id)

    # ------------------------------------------------------------------ sending
    def _apply(self, hh: Any, vacancy_id: str, message: str, summary: RunSummary) -> bool:
        resume_id = str(self.config.get_in("hh.resume_id", "")).strip()
        if not resume_id:
            raise WorkerConfigError("Не выбран resume-ID hh.ru — отклик отправить нельзя.")
        if self._sent_attempts:
            low = int(self.config.get_in("runtime.auto_delay_min", 15))
            high = int(self.config.get_in("runtime.auto_delay_max", 45))
            if high < low:
                low, high = high, low
            delay = self._rng.uniform(max(0, low), max(0, high))
            if delay > 0:
                self.log.info("Пауза перед откликом: %.0f сек.", delay)
                self._sleep(delay)
        self._sent_attempts += 1
        try:
            hh.apply(vacancy_id, resume_id, message)
        except HHApiError as exc:
            if _is_already_applied(exc):
                self.storage.set_status(vacancy_id, STATUS_APPLIED, "")
                summary.applied += 1
                self.log.info("Вакансия %s уже имеет отклик — считаю отправленной", vacancy_id)
                return True
            return self._fail_application(vacancy_id, exc, summary)
        except Exception as exc:
            return self._fail_application(vacancy_id, exc, summary)
        self.storage.set_status(vacancy_id, STATUS_APPLIED, "")
        summary.applied += 1
        self.log.info("Отклик отправлен: %s", vacancy_id)
        return True

    def _fail_application(
        self, vacancy_id: str, exc: Exception, summary: RunSummary
    ) -> bool:
        message = str(exc)
        summary.failed += 1
        summary.errors.append(truncate(message, 220))
        self.storage.set_status(vacancy_id, STATUS_FAILED, message[:1000])
        self.storage.log_event("ERROR", message, vacancy_id)
        self.log.error("Не удалось отправить отклик %s: %s", vacancy_id, message)
        return False

    # ------------------------------------------------------------------ search
    def _search_params(self, page: int, per_page: int) -> dict[str, Any]:
        salary = self.config.get_in("search.salary", None)
        try:
            salary_value = int(salary) if salary not in (None, "", 0) else None
        except (TypeError, ValueError):
            salary_value = None
        params: dict[str, Any] = {
            "text": str(self.config.get_in("search.text", "")).strip(),
            "area": self.config.get_in("search.area", []) or [],
            "experience": str(self.config.get_in("search.experience", "")).strip(),
            "schedule": str(self.config.get_in("search.schedule", "")).strip(),
            "order_by": str(self.config.get_in("search.order_by", "publication_time")),
            "per_page": per_page,
            "page": page,
        }
        if salary_value:
            params["salary"] = salary_value
        if self.config.get_in("search.only_with_salary", False):
            params["only_with_salary"] = "true"
        return params

    @staticmethod
    def _vacancy_record(
        item: dict[str, Any], details: dict[str, Any] | None = None
    ) -> dict[str, str]:
        source = details or item
        employer = source.get("employer") or item.get("employer") or {}
        area = source.get("area") or item.get("area") or {}
        vacancy_id = str(source.get("id") or item.get("id") or "")
        return {
            "vacancy_id": vacancy_id,
            "name": str(source.get("name") or item.get("name") or "").strip(),
            "employer": str(employer.get("name") or "").strip(),
            "area": str(area.get("name") or "").strip(),
            "salary": salary_text(source.get("salary") or item.get("salary")),
            "url": str(
                source.get("alternate_url")
                or item.get("alternate_url")
                or f"https://hh.ru/vacancy/{vacancy_id}"
            ),
            "description": strip_html(str(source.get("description") or "")),
        }

    def _hh_web_params(self) -> dict[str, Any]:
        salary = self.config.get_in("search.salary", None)
        try:
            salary_value = int(salary) if salary not in (None, "", 0) else None
        except (TypeError, ValueError):
            salary_value = None
        return {
            "text": str(self.config.get_in("search.text", "")).strip(),
            "area": self.config.get_in("search.area", []) or [],
            "experience": str(self.config.get_in("search.experience", "")).strip(),
            "schedule": str(self.config.get_in("search.schedule", "")).strip(),
            "salary": salary_value,
            "only_with_salary": bool(self.config.get_in("search.only_with_salary", False)),
            "order_by": str(self.config.get_in("search.order_by", "publication_time")),
        }

    def _search_hh_web(self, summary: RunSummary) -> None:
        """Discover vacancies via the public hh.ru search page (no JSON API)."""
        from src.core import vacancy_import

        params = self._hh_web_params()
        metro_selectors = [
            str(item).strip()
            for item in (self.config.get_in("search.metro", []) or [])
            if str(item).strip()
        ]
        if metro_selectors:
            area_value = str(self.config.get_in("search.metro_area", "")).strip()
            if not area_value:
                area_list = self.config.get_in("search.area", []) or []
                if isinstance(area_list, list) and area_list:
                    area_value = str(area_list[0]).strip()
                elif isinstance(area_list, str):
                    area_value = area_list.strip()
            area_id = ""
            try:
                if area_value:
                    area_id = (
                        area_value
                        if area_value.isdigit()
                        else vacancy_import.resolve_area_id(area_value)
                    )
            except Exception as exc:
                summary.errors.append(truncate(f"Город для метро: {exc}", 220))
            if area_id:
                try:
                    metro_ids = vacancy_import.resolve_metro_ids(area_id, metro_selectors)
                    if metro_ids:
                        params["metro"] = metro_ids
                        self.log.info(
                            "Фильтр метро: %s станций (город %s)", len(metro_ids), area_id
                        )
                except Exception as exc:
                    summary.errors.append(truncate(f"Метро: {exc}", 220))
            else:
                self.log.warning(
                    "Метро задано, но не удалось определить город (area). "
                    "Фильтр метро пропущен."
                )
        pages = max(1, min(20, int(self.config.get_in("search.pages", 2))))
        max_new = max(1, int(self.config.get_in("search.max_per_run", 10)))
        processed = 0
        for page in range(pages):
            if processed >= max_new:
                break
            try:
                urls = vacancy_import.search_hh_web(page=page, **params)
            except Exception as exc:
                summary.errors.append(truncate(f"hh.ru веб-поиск: {exc}", 220))
                break
            if not urls:
                break
            for url in urls:
                if processed >= max_new:
                    break
                vacancy_id = vacancy_import.vacancy_id_from_url(url)
                if self.storage.is_seen(vacancy_id):
                    continue
                processed += 1
                try:
                    record = vacancy_import.fetch_vacancy_from_url(
                        url,
                        browser_fallback=bool(
                            self.config.get_in("import.browser_fallback", True)
                        ),
                    )
                except Exception as exc:
                    summary.errors.append(truncate(f"{url}: {exc}", 220))
                    continue
                self._process_external(record, summary)

    def _search_vacancies(self, hh: Any, summary: RunSummary) -> None:
        title_words = split_words(self.config.get_in("search.stop_words_title", []))
        description_words = split_words(
            self.config.get_in("search.stop_words_description", [])
        )
        per_page = max(1, min(100, int(self.config.get_in("search.per_page", 20))))
        pages = max(1, min(20, int(self.config.get_in("search.pages", 2))))
        max_new = max(1, int(self.config.get_in("search.max_per_run", 10)))
        processed = 0
        reached_limit = False

        for page in range(0, pages):
            if reached_limit:
                break
            try:
                payload = hh.search_vacancies(self._search_params(page, per_page))
            except HHApiError as exc:
                message = f"Поиск вакансий не удался: {exc}"
                summary.errors.append(message)
                self.log.error(message)
                break
            except Exception as exc:
                message = f"Поиск вакансий не удался: {exc}"
                summary.errors.append(message)
                self.log.exception(message)
                break
            items = payload.get("items") if isinstance(payload, dict) else None
            if not items:
                break
            self.log.info("Страница %s: найдено %s вакансий", page, len(items))
            for item in items:
                if not isinstance(item, dict):
                    continue
                if processed >= max_new:
                    reached_limit = True
                    break
                vacancy_id = str(item.get("id") or "")
                if not vacancy_id or self.storage.is_seen(vacancy_id):
                    continue
                processed += 1
                summary.searched += 1
                try:
                    self._process_vacancy(
                        hh, item, title_words, description_words, summary
                    )
                except WorkerConfigError:
                    raise
                except Exception as exc:
                    self.log.exception("Ошибка обработки вакансии %s: %s", vacancy_id, exc)
                    summary.errors.append(f"Вакансия {vacancy_id}: {exc}")
                    if self.storage.is_seen(vacancy_id):
                        self.storage.set_status(
                            vacancy_id, STATUS_FAILED, str(exc)[:1000]
                        )
        if reached_limit:
            self.log.info("Достигнут лимит новых вакансий за запуск: %s", max_new)

    def _process_vacancy(
        self,
        hh: Any,
        item: dict[str, Any],
        title_words: list[str],
        description_words: list[str],
        summary: RunSummary,
    ) -> None:
        record = self._vacancy_record(item)
        vacancy_id = record["vacancy_id"]
        stop_word = contains_any(record["name"], title_words)
        if stop_word:
            self.storage.add_vacancy(
                vacancy_id,
                name=record["name"],
                employer=record["employer"],
                url=record["url"],
                area=record["area"],
                salary=record["salary"],
                status=STATUS_SKIPPED_STOPWORD,
            )
            self.storage.update_vacancy(
                vacancy_id, error=f"Стоп-слово в названии: {stop_word}"
            )
            summary.skipped += 1
            self.log.info("Пропуск «%s»: стоп-слово в названии «%s»", record["name"], stop_word)
            return

        try:
            details = hh.get_vacancy(vacancy_id)
        except HHApiError as exc:
            message = f"Не удалось загрузить описание вакансии {vacancy_id}: {exc}"
            summary.errors.append(message)
            summary.failed += 1
            self.storage.add_vacancy(
                vacancy_id,
                name=record["name"],
                employer=record["employer"],
                url=record["url"],
                area=record["area"],
                salary=record["salary"],
                status=STATUS_FAILED,
            )
            self.storage.update_vacancy(vacancy_id, error=str(exc)[:1000])
            self.log.error(message)
            return

        record = self._vacancy_record(item, details)
        if not self.storage.add_vacancy(
            vacancy_id,
            name=record["name"],
            employer=record["employer"],
            url=record["url"],
            area=record["area"],
            salary=record["salary"],
        ):
            return

        stop_word = contains_any(record["description"], description_words)
        if stop_word:
            self.storage.set_status(
                vacancy_id,
                STATUS_SKIPPED_STOPWORD,
                f"Стоп-слово в описании: {stop_word}",
            )
            summary.skipped += 1
            self.log.info("Пропуск «%s»: стоп-слово в описании «%s»", record["name"], stop_word)
            return

        vacancy = {
            "name": record["name"],
            "employer": record["employer"],
            "area": record["area"],
            "salary": record["salary"],
            "description": record["description"],
            "url": record["url"],
        }
        if self._deepseek is None:
            self._deepseek = self._build_deepseek()
        self.log.info("Оцениваю вакансию: %s — %s", record["name"], record["employer"])
        try:
            evaluation = self._deepseek.evaluate_vacancy(
                vacancy,
                resume_text=str(self.config.get_in("resume.base_text", "")),
                resume_title=str(self.config.get_in("hh.resume_title", "")),
                extra_instructions=str(
                    self.config.get_in("deepseek.extra_instructions", "")
                ),
                system_prompt=str(self.config.get_in("deepseek.system_prompt", "")).strip()
                or None,
            )
        except DeepSeekError as exc:
            message = f"DeepSeek не смог обработать вакансию {vacancy_id}: {exc}"
            summary.failed += 1
            summary.errors.append(truncate(message, 220))
            self.storage.set_status(vacancy_id, STATUS_FAILED, str(exc)[:1000])
            self.log.error(message)
            return
        except Exception as exc:
            message = f"Ошибка DeepSeek для {vacancy_id}: {exc}"
            summary.failed += 1
            summary.errors.append(truncate(message, 220))
            self.storage.set_status(vacancy_id, STATUS_FAILED, str(exc)[:1000])
            self.log.exception(message)
            return

        self.storage.update_vacancy(
            vacancy_id,
            relevance=evaluation.relevance,
            cover_letter=evaluation.cover_letter,
            resume_tips=evaluation.resume_tips,
            tailored_resume=evaluation.tailored_resume,
            clarifying_questions=evaluation.clarifying_questions,
        )
        threshold = max(0, min(10, int(self.config.get_in("deepseek.relevance_threshold", 6))))
        if evaluation.relevance < threshold:
            self.storage.set_status(
                vacancy_id,
                STATUS_SKIPPED_RELEVANCE,
                f"Релевантность {evaluation.relevance}/10 ниже порога {threshold}",
            )
            summary.skipped += 1
            self.log.info(
                "Пропуск «%s»: релевантность %s/10 < %s",
                record["name"],
                evaluation.relevance,
                threshold,
            )
            return

        self.log.info(
            "«%s»: релевантность %s/10 — готовлю отклик",
            record["name"],
            evaluation.relevance,
        )
        mode = self.config.get_in("mail.mode", "confirm")
        if mode == "auto":
            self._apply(hh, vacancy_id, evaluation.cover_letter, summary)
        else:
            self._send_approval(
                vacancy_id,
                record["name"],
                record["employer"],
                record["url"],
                evaluation.relevance,
                evaluation.cover_letter,
                evaluation.tailored_resume,
                evaluation.clarifying_questions,
                summary,
            )

    def _send_approval(
        self,
        vacancy_id: str,
        name: str,
        employer: str,
        url: str,
        relevance: int,
        cover_letter: str,
        tailored_resume: str,
        clarifying_questions: str,
        summary: RunSummary,
    ) -> None:
        token = pysecrets.token_hex(6)
        subject = f"[HH-APPROVE #{token}] {truncate(name, 110)}"
        body = build_approval_email(name, employer, url, relevance, cover_letter, token)
        if clarifying_questions.strip():
            body += "\n\nВопросы для усиления опорного резюме:\n" + clarifying_questions.strip()
        body += (
            "\n\nВо вложении — адаптированное под вакансию резюме и сопроводительное "
            "письмо. Отклик можно отправить вручную по ссылке выше."
        )
        attachments: list[tuple[str, bytes, str, str]] = []
        try:
            from src.core import documents

            attachments = documents.build_attachments(
                vacancy_id,
                name,
                employer,
                tailored_resume,
                cover_letter,
                self.documents_dir,
            )
        except Exception as exc:
            self.log.warning("Не удалось собрать DOCX для %s: %s", vacancy_id, exc)
        if self._mail is None:
            self._mail = self._build_mail()
        try:
            self._mail.send(
                subject,
                body,
                headers={
                    "X-HH-Auto-Agent": "approval",
                    "X-HH-Approval-Token": token,
                },
                attachments=attachments or None,
            )
        except MailError as exc:
            message = f"Не удалось отправить письмо-подтверждение по «{name}»: {exc}"
            summary.failed += 1
            summary.errors.append(truncate(message, 220))
            self.storage.set_status(vacancy_id, STATUS_FAILED, str(exc)[:1000])
            self.log.error(message)
            return
        except Exception as exc:
            message = f"Ошибка почты для «{name}»: {exc}"
            summary.failed += 1
            summary.errors.append(truncate(message, 220))
            self.storage.set_status(vacancy_id, STATUS_FAILED, str(exc)[:1000])
            self.log.exception(message)
            return
        self.storage.create_approval(vacancy_id, token, subject)
        self.storage.set_status(vacancy_id, STATUS_QUEUED, "")
        summary.queued += 1
        self.log.info("Письмо-подтверждение отправлено для «%s» (код %s)", name, token)
