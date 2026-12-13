"""Step 3 — mailbox provider, app password and SMTP/IMAP check."""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
)

from src.core.mail_client import PROVIDERS, MailClient, MailSettings
from src.core.secrets import MAIL_PASSWORD
from src.wizard.async_utils import run_async
from src.wizard.guide_page import GuidePage
from src.wizard.widgets import (
    button,
    button_row,
    password_edit,
    reveal_checkbox,
    set_status,
    status_label,
)

PROVIDER_ORDER = ["mail.ru", "yandex.ru", "gmail.com", "outlook.com", "custom"]


class MailPage(GuidePage):
    def __init__(self, wizard) -> None:
        super().__init__(wizard, "mail_app_password", "Шаг 3. Почта для подтверждений")
        self.wiz = wizard
        config = wizard.config

        self.add_heading("Ящик для подтверждения откликов")
        self.add_info(
            "Выберите почтовый сервис, включите доступ по IMAP/SMTP и создайте "
            "<b>пароль для внешних приложений</b>. Обычный пароль от аккаунта "
            "не подойдёт. Письма с подтверждением будут приходить на этот же ящик."
        )

        self.provider = QComboBox()
        for key in PROVIDER_ORDER:
            self.provider.addItem(PROVIDERS[key].title, key)
        saved_provider = str(config.get_in("mail.provider", "mail.ru"))
        index = self.provider.findData(saved_provider)
        self.provider.setCurrentIndex(index if index >= 0 else 0)
        self._initializing = True

        self.email = QLineEdit(str(config.get_in("mail.email", "")))
        self.email.setPlaceholderText("you@example.ru")
        self.password = password_edit("Пароль для внешних приложений")
        self.password.setText(wizard.secrets.get(MAIL_PASSWORD) or "")

        self.provider_note = QLabel()
        self.provider_note.setWordWrap(True)
        self.provider_note.setTextFormat(Qt.TextFormat.RichText)
        self.provider_note.setOpenExternalLinks(True)
        self.provider_note.setObjectName("infoLabel")

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        form.addRow("Сервис", self.provider)
        form.addRow("Email", self.email)
        form.addRow("Пароль приложения", self.password)
        form.addRow("", reveal_checkbox(self.password))
        self.form.addLayout(form)
        self.form.addWidget(self.provider_note)

        self.advanced = QGroupBox("Дополнительно: серверы и папка")
        self.advanced.setCheckable(True)
        self.advanced.setChecked(saved_provider == "custom")
        advanced_layout = QVBoxLayout(self.advanced)
        advanced_form = QFormLayout()
        self.smtp_host = QLineEdit(str(config.get_in("mail.smtp_host", "")))
        self.smtp_port = QSpinBox()
        self.smtp_port.setRange(1, 65535)
        self.smtp_port.setValue(int(config.get_in("mail.smtp_port", 465) or 465))
        self.smtp_ssl = QCheckBox("SSL (465). Снимите для STARTTLS (587)")
        self.smtp_ssl.setChecked(bool(config.get_in("mail.smtp_ssl", True)))
        self.imap_host = QLineEdit(str(config.get_in("mail.imap_host", "")))
        self.imap_port = QSpinBox()
        self.imap_port.setRange(1, 65535)
        self.imap_port.setValue(int(config.get_in("mail.imap_port", 993) or 993))
        self.imap_folder = QLineEdit(str(config.get_in("mail.imap_folder", "INBOX")))
        advanced_form.addRow("SMTP-сервер", self.smtp_host)
        advanced_form.addRow("SMTP-порт", self.smtp_port)
        advanced_form.addRow("", self.smtp_ssl)
        advanced_form.addRow("IMAP-сервер", self.imap_host)
        advanced_form.addRow("IMAP-порт", self.imap_port)
        advanced_form.addRow("Папка входящих", self.imap_folder)
        advanced_layout.addLayout(advanced_form)
        self.form.addWidget(self.advanced)

        self.check_button = button("Проверить почту", primary=True)
        self.check_button.clicked.connect(self._check_mail)
        self.add_widget(button_row(self.check_button))
        self.status = status_label()
        self.add_widget(self.status)
        self.add_stretch()

        self.provider.currentIndexChanged.connect(self._on_provider_changed)
        for widget in (self.email, self.password, self.smtp_host, self.imap_host):
            widget.textChanged.connect(self.completeChanged.emit)
        self.provider.currentIndexChanged.connect(self.completeChanged.emit)
        self._on_provider_changed()
        self._initializing = False

    # ------------------------------------------------------------------ provider
    def _on_provider_changed(self) -> None:
        key = str(self.provider.currentData())
        provider = PROVIDERS.get(key, PROVIDERS["custom"])
        if provider.smtp_host and (
            not getattr(self, "_initializing", False) or not self.smtp_host.text().strip()
        ):
            self.smtp_host.setText(provider.smtp_host)
            self.imap_host.setText(provider.imap_host)
            self.smtp_port.setValue(provider.smtp_port)
            self.imap_port.setValue(provider.imap_port)
            self.smtp_ssl.setChecked(provider.smtp_ssl)
        note = provider.note
        if provider.help_url:
            note += f"<br><a href='{provider.help_url}'>Инструкция по паролю приложения</a>"
        self.provider_note.setText(note)
        if key == "custom":
            self.advanced.setChecked(True)

    def isComplete(self) -> bool:  # noqa: N802 - Qt API
        return bool(
            self.email.text().strip()
            and self.password.text().strip()
            and self.smtp_host.text().strip()
            and self.imap_host.text().strip()
        )

    # ------------------------------------------------------------------ check
    def _check_mail(self) -> None:
        settings = MailSettings(
            provider=str(self.provider.currentData()),
            email=self.email.text().strip(),
            password=self.password.text(),
            smtp_host=self.smtp_host.text().strip(),
            smtp_port=self.smtp_port.value(),
            smtp_ssl=self.smtp_ssl.isChecked(),
            imap_host=self.imap_host.text().strip(),
            imap_port=self.imap_port.value(),
            imap_folder=self.imap_folder.text().strip() or "INBOX",
        )
        self.check_button.setEnabled(False)
        set_status(self.status, "Подключаюсь к SMTP и IMAP…", "info")

        def work():
            return MailClient(settings).check()

        def done(result) -> None:
            self.check_button.setEnabled(True)
            ok, message = result
            set_status(self.status, message, "ok" if ok else "error")

        def failed(message: str) -> None:
            self.check_button.setEnabled(True)
            set_status(self.status, f"Ошибка проверки почты: {message}", "error")

        run_async(self, work, done, failed)
