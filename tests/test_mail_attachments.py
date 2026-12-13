"""Tests for building the outbound e-mail message with attachments."""
from __future__ import annotations

from src.core.mail_client import MailClient, MailSettings


def test_build_message_with_attachment():
    settings = MailSettings(
        provider="custom",
        email="me@example.com",
        password="secret",
        smtp_host="smtp.example.com",
    )
    client = MailClient(settings)
    message = client.build_message(
        "Subj", "Body", attachments=[("f.txt", b"hi", "text", "plain")]
    )
    assert message["Subject"] == "Subj"
    filenames = [part.get_filename() for part in message.iter_attachments()]
    assert filenames == ["f.txt"]
