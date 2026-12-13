"""DeepSeek API client (OpenAI-compatible) for relevance scoring and letters."""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any

import httpx

from src.core.textutils import strip_html, truncate

logger = logging.getLogger(__name__)

try:  # openai is optional at import time so tests can import parsing helpers
    from openai import OpenAI
except ImportError:  # pragma: no cover - dependency is in requirements.txt
    OpenAI = None  # type: ignore[assignment]

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-chat"
MAX_COVER_LETTER = 1900
MAX_DESCRIPTION_CHARS = 12_000
MAX_RESUME_CHARS = 15_000
MAX_TAILORED_RESUME = 8000
MAX_CLARIFYING = 1500

SYSTEM_PROMPT = """Ты — карьерный консультант и технический рекрутер.
Твоя задача: оценить, насколько кандидат подходит вакансии, и подготовить
материалы для отклика на русском языке.

Правила:
1. Используй ТОЛЬКО факты из резюме кандидата. Не выдумывай опыт, компании,
   технологии, цифры и достижения.
2. relevance — целое число 0–10, где 10 — идеальное совпадение.
3. cover_letter — краткое деловое письмо 600–900 символов, 3–5 абзацев.
   Без воды, клише и фраз вроде «я очень мотивирован». Покажи 2–3 конкретных
   совпадения с требованиями вакансии. Без markdown-разметки.
4. tailored_resume — резюме кандидата, адаптированное под ЭТУ вакансию:
   переставь акценты, вынеси вперёд релевантный опыт, навыки и достижения,
   перефразируй формулировки под требования. ВАЖНО: не добавляй новых фактов
   и не меняй смысл — только подача и порядок. 1500–4000 символов, обычный
   текст с заголовками разделов.
5. resume_tips — 2–4 коротких пункта, что усилить под вакансию. Если улучшать
   нечего — верни пустую строку.
6. clarifying_questions — 0–3 вопроса кандидату, ответы на которые помогут
   усилить опорное резюме (уточнить достижения, цифры, инструменты). Если
   вопросов нет — верни пустую строку.

Верни строго один JSON-объект:
{"relevance": <целое 0-10>, "cover_letter": "<письмо>", "resume_tips": "<советы>",
 "tailored_resume": "<адаптированное резюме>", "clarifying_questions": "<вопросы>"}
"""


class DeepSeekError(Exception):
    pass


@dataclass
class Evaluation:
    relevance: int
    cover_letter: str
    resume_tips: str = ""
    tailored_resume: str = ""
    clarifying_questions: str = ""
    raw: str = ""


def vacancy_to_prompt(vacancy: dict[str, Any]) -> str:
    name = str(vacancy.get("name") or "").strip()
    employer = str(vacancy.get("employer") or "").strip()
    area = str(vacancy.get("area") or "").strip()
    salary = str(vacancy.get("salary") or "").strip()
    description = truncate(
        strip_html(str(vacancy.get("description") or "")), MAX_DESCRIPTION_CHARS
    )
    lines = [f"Вакансия: {name}", f"Компания: {employer or 'не указана'}"]
    if area:
        lines.append(f"Регион: {area}")
    if salary:
        lines.append(f"Зарплата: {salary}")
    lines.append("")
    lines.append("Описание вакансии:")
    lines.append(description or "(описание не загружено)")
    return "\n".join(lines)


def build_messages(
    vacancy: dict[str, Any],
    resume_text: str,
    resume_title: str = "",
    extra_instructions: str = "",
    system_prompt: str | None = None,
) -> list[dict[str, str]]:
    resume_block = truncate((resume_text or "").strip(), MAX_RESUME_CHARS)
    if not resume_block:
        resume_block = (
            "Полный текст резюме не загружен. Опирайся только на название резюме "
            "и не придумывай опыт."
        )
    title_line = f"Название резюме: {resume_title}\n" if resume_title else ""
    user_prompt = (
        f"{title_line}Текст резюме кандидата:\n{resume_block}\n\n"
        f"{vacancy_to_prompt(vacancy)}\n\n"
        "Оцени релевантность и подготовь ответ в формате JSON из системной инструкции."
    )
    if extra_instructions.strip():
        user_prompt += f"\n\nДополнительные пожелания кандидата: {extra_instructions.strip()}"
    return [
        {"role": "system", "content": (system_prompt or SYSTEM_PROMPT)},
        {"role": "user", "content": user_prompt},
    ]


def _extract_json_object(text: str) -> dict[str, Any]:
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            return data
    except ValueError:
        pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            data = json.loads(cleaned[start : end + 1])
            if isinstance(data, dict):
                return data
        except ValueError:
            pass
    raise DeepSeekError("Ответ модели не содержит корректный JSON.")


def parse_evaluation(content: str) -> Evaluation:
    data = _extract_json_object(content)
    raw_relevance = data.get("relevance", 0)
    if isinstance(raw_relevance, str):
        match = re.search(r"\d+(?:[.,]\d+)?", raw_relevance)
        raw_relevance = match.group(0).replace(",", ".") if match else 0
    try:
        relevance = int(round(float(raw_relevance)))
    except (TypeError, ValueError):
        relevance = 0
    relevance = max(0, min(10, relevance))
    letter = str(data.get("cover_letter") or data.get("message") or "").strip()
    tips = str(data.get("resume_tips") or "").strip()
    tailored = str(data.get("tailored_resume") or data.get("tailored_cv") or "").strip()
    clarifying = str(
        data.get("clarifying_questions") or data.get("questions") or ""
    ).strip()
    if not letter:
        raise DeepSeekError("Модель вернула пустое сопроводительное письмо.")
    if len(letter) > MAX_COVER_LETTER:
        letter = truncate(letter, MAX_COVER_LETTER)
    if len(tailored) > MAX_TAILORED_RESUME:
        tailored = truncate(tailored, MAX_TAILORED_RESUME)
    if len(clarifying) > MAX_CLARIFYING:
        clarifying = truncate(clarifying, MAX_CLARIFYING)
    return Evaluation(
        relevance=relevance,
        cover_letter=letter,
        resume_tips=tips,
        tailored_resume=tailored,
        clarifying_questions=clarifying,
        raw=content,
    )


class DeepSeekClient:
    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        model: str = DEFAULT_MODEL,
        temperature: float = 0.4,
        max_tokens: int = 1600,
        timeout: float = 90.0,
        client: Any = None,
    ) -> None:
        if not (api_key or "").strip():
            raise DeepSeekError("Не задан DeepSeek API Key.")
        self.api_key = api_key.strip()
        self.base_url = (base_url or DEFAULT_BASE_URL).strip().rstrip("/")
        model_name = (model or DEFAULT_MODEL).strip()
        if model_name == "deepseek-flash":  # legacy value from early prompt
            model_name = DEFAULT_MODEL
        self.model = model_name
        self.temperature = float(temperature)
        self.max_tokens = int(max_tokens)
        if client is not None:
            self._client = client
        else:
            if OpenAI is None:
                raise DeepSeekError(
                    "Пакет openai не установлен. Выполните: pip install -r requirements.txt"
                )
            self._client = OpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=timeout,
                max_retries=1,
            )

    # ------------------------------------------------------------------ checks
    def _balance_url(self) -> str:
        base = self.base_url
        if base.endswith("/v1"):
            base = base[:-3]
        return f"{base}/user/balance"

    def check_key(self) -> tuple[bool, str]:
        try:
            response = httpx.get(
                self._balance_url(),
                headers={"Authorization": f"Bearer {self.api_key}"},
                timeout=httpx.Timeout(15.0, connect=8.0),
            )
        except httpx.HTTPError as exc:
            return False, f"Сетевая ошибка: {exc}"
        if response.status_code == 401:
            return False, "Ключ не принят (HTTP 401). Проверьте ключ DeepSeek."
        if response.status_code >= 400:
            return False, f"HTTP {response.status_code}: {response.text[:200]}"
        try:
            payload = response.json()
        except ValueError:
            return True, "Ключ принят (ответ без JSON)."
        available = payload.get("is_available") if isinstance(payload, dict) else None
        infos = payload.get("balance_infos") if isinstance(payload, dict) else None
        parts: list[str] = []
        for info in infos or []:
            if not isinstance(info, dict):
                continue
            total = info.get("total_balance")
            currency = info.get("currency", "")
            if total is not None:
                parts.append(f"{total} {currency}".strip())
        balance = ", ".join(parts) if parts else "нет данных о балансе"
        if available is False:
            return True, f"Ключ принят, но баланс исчерпан: {balance}."
        return True, f"Ключ действителен. Баланс: {balance}."

    # ------------------------------------------------------------------ generation
    def evaluate_vacancy(
        self,
        vacancy: dict[str, Any],
        resume_text: str,
        resume_title: str = "",
        extra_instructions: str = "",
        system_prompt: str | None = None,
    ) -> Evaluation:
        messages = build_messages(
            vacancy, resume_text, resume_title, extra_instructions, system_prompt
        )
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        try:
            try:
                response = self._client.chat.completions.create(
                    response_format={"type": "json_object"}, **kwargs
                )
            except Exception as exc:  # some models/proxies reject response_format
                if "response_format" not in str(exc).lower():
                    raise
                logger.info("DeepSeek: response_format не поддержан, повтор без него")
                response = self._client.chat.completions.create(**kwargs)
        except Exception as exc:
            raise DeepSeekError(f"Ошибка DeepSeek API: {exc}") from exc

        choices = getattr(response, "choices", None) or []
        if not choices:
            raise DeepSeekError("DeepSeek вернул пустой список choices.")
        content = getattr(choices[0].message, "content", None)
        if not content:
            raise DeepSeekError("DeepSeek вернул пустой ответ модели.")
        usage = getattr(response, "usage", None)
        if usage is not None:
            logger.info(
                "DeepSeek: модель %s, токены prompt=%s completion=%s",
                self.model,
                getattr(usage, "prompt_tokens", "?"),
                getattr(usage, "completion_tokens", "?"),
            )
        return parse_evaluation(str(content))
