"""Email client: SMTP sending and IMAP polling for approval replies."""
from __future__ import annotations

import email
import imaplib
import logging
import re
import smtplib
import ssl
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from email.header import decode_header
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime
from typing import Any, Iterator

from src.core.textutils import strip_html

logger = logging.getLogger(__name__)

APPROVAL_SUBJECT_RE = re.compile(r"HH-APPROVE\s*#([A-Za-z0-9_-]+)", re.IGNORECASE)
MAX_FETCH_MESSAGES = 200
IMAP_MONTHS = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)


@dataclass(frozen=True)
class MailProvider:
    key: str
    title: str
    smtp_host: str
    smtp_port: int
    smtp_ssl: bool
    imap_host: str
    imap_port: int
    note: str
    help_url: str


PROVIDERS: dict[str, MailProvider] = {
    "mail.ru": MailProvider(
        key="mail.ru",
        title="Mail.ru",
        smtp_host="smtp.mail.ru",
        smtp_port=465,
        smtp_ssl=True,
        imap_host="imap.mail.ru",
        imap_port=993,
        note=(
            "Включите доступ по IMAP/SMTP: Настройки → Все настройки → "
            "Почтовые программы. Затем создайте «Пароль для внешних приложений» "
            "в разделе Безопасность и используйте его вместо обычного пароля."
        ),
        help_url="https://help.mail.ru/mail/security/app-passwords",
    ),
    "yandex.ru": MailProvider(
        key="yandex.ru",
        title="Яндекс Почта",
        smtp_host="smtp.yandex.ru",
        smtp_port=465,
        smtp_ssl=True,
        imap_host="imap.yandex.ru",
        imap_port=993,
        note=(
            "Включите «Порталы и почтовые программы» в настройках почты и создайте "
            "пароль приложения: id.yandex.ru → Безопасность → Пароли приложений. "
            "Обычный пароль от аккаунта для SMTP/IMAP не подойдёт."
        ),
        help_url="https://id.yandex.ru/security/app-passwords",
    ),
    "gmail.com": MailProvider(
        key="gmail.com",
        title="Gmail",
        smtp_host="smtp.gmail.com",
        smtp_port=465,
        smtp_ssl=True,
        imap_host="imap.gmail.com",
        imap_port=993,
        note=(
            "Включите двухэтапную аутентификацию и создайте пароль приложения "
            "(Google Account → Security → App passwords). Обычный пароль не работает."
        ),
        help_url="https://myaccount.google.com/apppasswords",
    ),
    "outlook.com": MailProvider(
        key="outlook.com",
        title="Outlook.com",
        smtp_host="smtp.office365.com",
        smtp_port=587,
        smtp_ssl=False,
        imap_host="outlook.office365.com",
        imap_port=993,
        note=(
            "Microsoft всё чаще требует OAuth для SMTP/IMAP. Если вход по паролю "
            "заблокирован, используйте другой ящик или настройте сервер вручную."
        ),
        help_url="https://support.microsoft.com/account-billing",
    ),
    "custom": MailProvider(
        key="custom",
        title="Другой сервер (вручную)",
        smtp_host="",
        smtp_port=465,
        smtp_ssl=True,
        imap_host="",
        imap_port=993,
        note="Укажите SMTP/IMAP-серверы и пароль приложения вашего почтового провайдера.",
        help_url="",
    ),
}


class MailError(Exception):
    pass


@dataclass
class MailSettings:
    provider: str
    email: str
    password: str
    smtp_host: str
    smtp_port: int = 465
    smtp_ssl: bool = True
    imap_host: str = ""
    imap_port: int = 993
    imap_folder: str = "INBOX"
    poll_days: int = 10

    @classmethod
    def from_config(cls, config: Any, password: str) -> "MailSettings":
        def get(key: str, default: Any = "") -> Any:
            if hasattr(config, "get_in"):
                return config.get_in(f"mail.{key}", default)
            return (config.get("mail") or {}).get(key, default)

        provider_key = str(get("provider", "mail.ru"))
        defaults = PROVIDERS.get(provider_key, PROVIDERS["custom"])
        return cls(
            provider=provider_key,
            email=str(get("email", "")).strip(),
            password=password or "",
            smtp_host=str(get("smtp_host", "") or defaults.smtp_host).strip(),
            smtp_port=int(get("smtp_port", 0) or defaults.smtp_port),
            smtp_ssl=bool(get("smtp_ssl", defaults.smtp_ssl)),
            imap_host=str(get("imap_host", "") or defaults.imap_host).strip(),
            imap_port=int(get("imap_port", 0) or defaults.imap_port),
            imap_folder=str(get("imap_folder", "INBOX") or "INBOX").strip(),
            poll_days=int(get("poll_days", 10) or 10),
        )


@dataclass
class ApprovalReply:
    token: str
    approved: bool
    text: str
    subject: str = ""
    sender: str = ""
    date: str = ""


def decode_mime_header(value: str | None) -> str:
    if not value:
        return ""
    try:
        chunks = decode_header(value)
    except Exception:
        return str(value)
    result: list[str] = []
    for chunk, charset in chunks:
        if isinstance(chunk, bytes):
            try:
                result.append(chunk.decode(charset or "utf-8", errors="replace"))
            except (LookupError, UnicodeDecodeError):
                result.append(chunk.decode("utf-8", errors="replace"))
        else:
            result.append(str(chunk))
    return "".join(result)


def extract_token(subject: str) -> str | None:
    match = APPROVAL_SUBJECT_RE.search(subject or "")
    return match.group(1) if match else None


_QUOTE_MARKERS = re.compile(
    r"(?im)^(?:"
    r"on .{0,200}wrote:|"
    r".{0,200}написал\(а\):|"
    r"-----original message-----|"
    r"-----\s*исходное сообщение\s*-----|"
    r"от:\s|from:\s|"
    r"_{10,}|"
    r"-{2,}\s*forwarded message"
    r")"
)


def strip_quoted(text: str) -> str:
    """Keep only the freshly typed part of a reply (quoted history removed)."""
    if not text:
        return ""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    match = _QUOTE_MARKERS.search(normalized)
    if match:
        normalized = normalized[: match.start()]
    lines = [line for line in normalized.split("\n") if not line.lstrip().startswith(">")]
    return "\n".join(lines).strip()


_YES_RE = re.compile(
    r"(?<![\w])(да|ок|окей|ага|yes|approve|approved|agree|отправляй|отправляйте|отправить)(?![\w])",
    re.IGNORECASE,
)
_NO_RE = re.compile(
    r"(?<![\w])(нет|no|skip|пропустить|пропускай|не\s+надо|не\s+отправляй|"
    r"не\s+хочу|отклон|отмена|cancel|decline)(?![\w])",
    re.IGNORECASE,
)
_PLUS_RE = re.compile(r"(?:^|\s)\+(?:\s|$)")


def approval_decision(text: str) -> bool | None:
    """Return True for approval, False for decline, None if unclear."""
    clean = strip_quoted(text)[:600]
    lowered = clean.casefold()
    if _NO_RE.search(lowered):
        return False
    if _PLUS_RE.search(lowered):
        return True
    if _YES_RE.search(lowered):
        return True
    return None


def format_imap_date(value: datetime) -> str:
    return f"{value.day:02d}-{IMAP_MONTHS[value.month - 1]}-{value.year}"


def _message_text(message: email.message.Message) -> str:
    plain = ""
    html = ""
    for part in message.walk() if message.is_multipart() else [message]:
        content_type = part.get_content_type()
        if content_type not in ("text/plain", "text/html"):
            continue
        payload = part.get_payload(decode=True)
        if payload is None:
            raw = part.get_payload()
            text = raw if isinstance(raw, str) else ""
        else:
            charset = part.get_content_charset() or "utf-8"
            try:
                text = payload.decode(charset, errors="replace")
            except LookupError:
                text = payload.decode("utf-8", errors="replace")
        if content_type == "text/plain" and not plain:
            plain = text
        elif content_type == "text/html" and not html:
            html = text
    if plain.strip():
        return plain
    if html:
        html = re.sub(
            r"<blockquote\b[^>]*>.*?</blockquote>",
            " ",
            html,
            flags=re.IGNORECASE | re.DOTALL,
        )
    return strip_html(html)


class MailClient:
    def __init__(self, settings: MailSettings) -> None:
        if not settings.email:
            raise MailError("Не заполнен адрес электронной почты.")
        if not settings.password:
            raise MailError("Не заполнен пароль для внешних приложений.")
        if not settings.smtp_host:
            raise MailError("Не заполнен SMTP-сервер.")
        self.settings = settings

    # ------------------------------------------------------------------ SMTP
    @contextmanager
    def _smtp(self) -> Iterator[smtplib.SMTP]:
        settings = self.settings
        context = ssl.create_default_context()
        server: smtplib.SMTP | None = None
        try:
            if settings.smtp_ssl:
                server = smtplib.SMTP_SSL(
                    settings.smtp_host, settings.smtp_port, timeout=25, context=context
                )
            else:
                server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=25)
                server.ehlo()
                server.starttls(context=context)
                server.ehlo()
            server.login(settings.email, settings.password)
            yield server
        except smtplib.SMTPAuthenticationError as exc:
            raise MailError(
                "SMTP: сервер отклонил логин/пароль. Для Mail.ru и Яндекс Почты нужен "
                "специальный пароль для внешних приложений, а не обычный пароль от аккаунта. "
                f"Ответ сервера: {exc}"
            ) from exc
        except smtplib.SMTPException as exc:
            raise MailError(f"SMTP: ошибка соединения с {settings.smtp_host}: {exc}") from exc
        except OSError as exc:
            raise MailError(
                f"SMTP: не удалось подключиться к {settings.smtp_host}:{settings.smtp_port}: {exc}"
            ) from exc
        finally:
            if server is not None:
                try:
                    server.quit()
                except Exception:
                    try:
                        server.close()
                    except Exception:
                        pass

    def build_message(
        self,
        subject: str,
        body: str,
        to: str | None = None,
        headers: dict[str, str] | None = None,
        attachments: list[tuple[str, bytes, str, str]] | None = None,
    ) -> EmailMessage:
        recipient = (to or self.settings.email).strip()
        message = EmailMessage()
        message["From"] = self.settings.email
        message["To"] = recipient
        message["Subject"] = subject
        message["Reply-To"] = self.settings.email
        for key, value in (headers or {}).items():
            message[key] = value
        message.set_content(body, charset="utf-8")
        for filename, data, maintype, subtype in attachments or []:
            message.add_attachment(
                data, maintype=maintype, subtype=subtype, filename=filename
            )
        return message

    def send(
        self,
        subject: str,
        body: str,
        to: str | None = None,
        headers: dict[str, str] | None = None,
        attachments: list[tuple[str, bytes, str, str]] | None = None,
    ) -> None:
        message = self.build_message(subject, body, to, headers, attachments)
        with self._smtp() as server:
            server.send_message(message)
        logger.info("Письмо отправлено на %s: %s", message["To"], subject)

    def check(self) -> tuple[bool, str]:
        """Verify SMTP and IMAP logins. Returns (ok, human readable message)."""
        settings = self.settings
        try:
            with self._smtp():
                pass
        except MailError as exc:
            return False, str(exc)
        try:
            with self._imap() as imap:
                status, _ = imap.select(settings.imap_folder, readonly=True)
                if status != "OK":
                    return False, f"IMAP: не удалось открыть папку {settings.imap_folder}."
        except MailError as exc:
            return False, str(exc)
        return (
            True,
            f"SMTP и IMAP доступны ({settings.email}). Можно отправлять письма "
            "и читать подтверждения.",
        )

    # ------------------------------------------------------------------ IMAP
    @contextmanager
    def _imap(self) -> Iterator[imaplib.IMAP4_SSL]:
        settings = self.settings
        if not settings.imap_host:
            raise MailError("Не заполнен IMAP-сервер.")
        client: imaplib.IMAP4_SSL | None = None
        try:
            client = imaplib.IMAP4_SSL(settings.imap_host, settings.imap_port, timeout=25)
            client.login(settings.email, settings.password)
            yield client
        except imaplib.IMAP4.error as exc:
            raise MailError(
                "IMAP: сервер отклонил логин/пароль. Проверьте, что включён доступ "
                f"по IMAP и используется пароль приложения. Ответ: {exc}"
            ) from exc
        except OSError as exc:
            raise MailError(
                f"IMAP: не удалось подключиться к {settings.imap_host}:{settings.imap_port}: {exc}"
            ) from exc
        finally:
            if client is not None:
                try:
                    client.logout()
                except Exception:
                    pass

    def fetch_approval_replies(self, poll_days: int | None = None) -> list[ApprovalReply]:
        """Return recognized yes/no replies to approval emails from the last N days."""
        days = int(poll_days if poll_days is not None else self.settings.poll_days)
        since = datetime.now() - timedelta(days=max(1, days))
        replies: list[ApprovalReply] = []
        with self._imap() as imap:
            status, _ = imap.select(self.settings.imap_folder, readonly=True)
            if status != "OK":
                raise MailError(f"IMAP: не удалось открыть папку {self.settings.imap_folder}.")
            status, data = imap.search(None, "SINCE", format_imap_date(since))
            if status != "OK" or not data:
                return replies
            message_ids = data[0].split()[-MAX_FETCH_MESSAGES:]
            for message_id in message_ids:
                status, fetched = imap.fetch(message_id, "(RFC822)")
                if status != "OK" or not fetched:
                    continue
                raw = next(
                    (item[1] for item in fetched if isinstance(item, tuple) and len(item) > 1),
                    None,
                )
                if not raw:
                    continue
                reply = self._parse_reply(raw)
                if reply is not None:
                    replies.append(reply)
        return replies

    def fetch_vacancy_links(self, poll_days: int | None = None) -> list[dict[str, str]]:
        """Return vacancy URLs found in recent inbox messages (phone sharing)."""
        from src.core.vacancy_import import extract_vacancy_urls

        days = int(poll_days if poll_days is not None else self.settings.poll_days)
        since = datetime.now() - timedelta(days=max(1, days))
        results: list[dict[str, str]] = []
        seen: set[str] = set()
        with self._imap() as imap:
            status, _ = imap.select(self.settings.imap_folder, readonly=True)
            if status != "OK":
                raise MailError(f"IMAP: не удалось открыть папку {self.settings.imap_folder}.")
            status, data = imap.search(None, "SINCE", format_imap_date(since))
            if status != "OK" or not data:
                return results
            for message_id in data[0].split()[-MAX_FETCH_MESSAGES:]:
                status, fetched = imap.fetch(message_id, "(RFC822)")
                if status != "OK" or not fetched:
                    continue
                raw = next(
                    (item[1] for item in fetched if isinstance(item, tuple) and len(item) > 1),
                    None,
                )
                if not raw:
                    continue
                try:
                    message = email.message_from_bytes(raw)
                except Exception:
                    continue
                if message.get("X-HH-Auto-Agent"):
                    continue
                subject = decode_mime_header(message.get("Subject"))
                sender = decode_mime_header(message.get("From"))
                chunks = [subject, _message_text(message)]
                for part in message.walk() if message.is_multipart() else [message]:
                    if part.get_content_type() == "text/html":
                        payload = part.get_payload(decode=True)
                        if payload:
                            charset = part.get_content_charset() or "utf-8"
                            try:
                                chunks.append(payload.decode(charset, errors="replace"))
                            except LookupError:
                                chunks.append(payload.decode("utf-8", errors="replace"))
                for url in extract_vacancy_urls("\n".join(chunks)):
                    if url in seen:
                        continue
                    seen.add(url)
                    results.append({"url": url, "subject": subject, "sender": sender})
        return results

    def _parse_reply(self, raw: bytes) -> ApprovalReply | None:
        try:
            message = email.message_from_bytes(raw)
        except Exception as exc:
            logger.warning("Не удалось разобрать письмо: %s", exc)
            return None
        # Never treat our own outbound confirmation email as an approval.
        if message.get("X-HH-Auto-Agent"):
            return None
        auto_submitted = str(message.get("Auto-Submitted") or "").strip().lower()
        if auto_submitted and auto_submitted != "no":
            return None
        subject = decode_mime_header(message.get("Subject"))
        token = extract_token(subject)
        if not token:
            return None
        is_reply = bool(message.get("In-Reply-To") or message.get("References")) or bool(
            re.match(r"^\s*(re|aw|fw|ответ)\s*:", subject, re.IGNORECASE)
        )
        if not is_reply:
            # Our own outbound approval email has the token but is not a reply.
            logger.info("Письмо с кодом подтверждения не является ответом — пропуск")
            return None
        body = _message_text(message)
        decision = approval_decision(body)
        if decision is None:
            return None
        sender = decode_mime_header(message.get("From"))
        sender_address = parseaddr(sender)[1].casefold()
        if sender_address and sender_address != self.settings.email.casefold():
            logger.warning(
                "Подтверждение от постороннего адреса %s проигнорировано", sender_address
            )
            return None
        try:
            date_value = parsedate_to_datetime(message.get("Date")).isoformat()
        except Exception:
            date_value = str(message.get("Date") or "")
        return ApprovalReply(
            token=token,
            approved=decision,
            text=strip_quoted(body)[:1500],
            subject=subject,
            sender=sender,
            date=date_value,
        )
