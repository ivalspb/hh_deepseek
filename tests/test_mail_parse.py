from __future__ import annotations

from datetime import datetime
from email.message import EmailMessage

from src.core.mail_client import (
    MailClient,
    MailSettings,
    approval_decision,
    decode_mime_header,
    extract_token,
    format_imap_date,
    strip_quoted,
)


def make_client() -> MailClient:
    return MailClient(
        MailSettings(
            provider="mail.ru",
            email="user@mail.ru",
            password="app-password",
            smtp_host="smtp.mail.ru",
            imap_host="imap.mail.ru",
        )
    )


def make_reply(body: str, subject: str = "Re: [HH-APPROVE #abc123] Python", **headers) -> bytes:
    message = EmailMessage()
    message["From"] = "user@mail.ru"
    message["To"] = "user@mail.ru"
    message["Subject"] = subject
    message["Date"] = "Wed, 13 Dec 2026 10:00:00 +0000"
    for key, value in headers.items():
        message[key] = value
    message.set_content(body, charset="utf-8")
    return message.as_bytes()


def test_extract_token_and_imap_date():
    assert extract_token("Re: [HH-APPROVE #abc123] Backend") == "abc123"
    assert extract_token("[HH-APPROVE #-x_1]") == "-x_1"
    assert extract_token("hello") is None
    assert format_imap_date(datetime(2026, 12, 13)) == "13-Dec-2026"


def test_decode_mime_header():
    assert decode_mime_header("=?utf-8?B?0J/RgNC40LLQtdGC?=") == "Привет"
    assert decode_mime_header(None) == ""


def test_approval_decision_words():
    assert approval_decision("Да") is True
    assert approval_decision("ок, отправляй") is True
    assert approval_decision("+") is True
    assert approval_decision("approve") is True
    assert approval_decision("Нет") is False
    assert approval_decision("no, skip") is False
    assert approval_decision("не понял") is None


def test_quoted_instructions_do_not_approve():
    body = (
        "Ок\n\n"
        "On Wed, 13 Dec 2026 at 10:00 user@mail.ru wrote:\n"
        "> Чтобы отправить отклик, ответьте «Да»\n"
    )
    assert strip_quoted(body).strip() == "Ок"
    assert approval_decision(body) is True

    quoted_only = (
        "On Wed, 13 Dec 2026 at 10:00 user@mail.ru wrote:\n"
        "> Чтобы отправить отклик, ответьте «Да»\n"
    )
    assert approval_decision(quoted_only) is None


def test_parse_reply_yes():
    reply = make_client()._parse_reply(make_reply("Да"))
    assert reply is not None
    assert reply.token == "abc123"
    assert reply.approved is True


def test_parse_reply_decline_and_skip_markers():
    client = make_client()
    assert client._parse_reply(make_reply("Нет")).approved is False  # type: ignore[union-attr]
    assert client._parse_reply(make_reply("не надо")).approved is False  # type: ignore[union-attr]
    assert client._parse_reply(make_reply("Да", "Без темы")) is None
    own = make_reply("Да", **{"X-HH-Auto-Agent": "approval"})
    assert client._parse_reply(own) is None
    auto = make_reply("Да", **{"Auto-Submitted": "auto-replied"})
    assert client._parse_reply(auto) is None
    assert client._parse_reply(make_reply("не понял")) is None


def test_foreign_sender_is_ignored():
    message = EmailMessage()
    message["From"] = "stranger@example.com"
    message["Subject"] = "Re: [HH-APPROVE #abc123] Python"
    message.set_content("Да", charset="utf-8")
    assert make_client()._parse_reply(message.as_bytes()) is None


def test_non_reply_email_is_ignored():
    # Our own outbound email has the token in the subject but no "Re:" marker
    # and no In-Reply-To/References headers.
    assert make_client()._parse_reply(
        make_reply("Да", "[HH-APPROVE #abc123] Python")
    ) is None
