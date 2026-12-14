"""QWizard that guides the user through all credentials and filters."""
from __future__ import annotations

from PyQt6.QtWidgets import QWizard

from src.core.deepseek_client import SYSTEM_PROMPT
from src.core.hh_client import HHClient
from src.core.secrets import (
    DEEPSEEK_API_KEY,
    HH_ACCESS_TOKEN,
    HH_CLIENT_SECRET,
    HH_REFRESH_TOKEN,
    MAIL_PASSWORD,
    SUPERJOB_APP_ID,
    SecretStore,
)
from src.core.settings import Config, load_config, parse_list, save_config
from src.wizard.page_deepseek import DeepSeekPage
from src.wizard.page_finish import FinishPage
from src.wizard.page_hh import HhKeysPage
from src.wizard.page_mail import MailPage
from src.wizard.page_resume import ResumeSearchPage

STYLESHEET = """
QWidget { font-family: 'Segoe UI', Arial, sans-serif; font-size: 10pt; color: #202733; }
QWizard, QWizardPage { background: #f6f7fb; }
#guidePanel {
    background: #ffffff;
    border: 1px solid #e1e5ee;
    border-radius: 12px;
}
#guideCaption { font-weight: 700; font-size: 11pt; color: #202733; }
#guideHint { color: #5b6472; font-size: 9pt; }
#sectionHeading { font-size: 13pt; font-weight: 700; margin-top: 6px; }
#infoLabel { color: #4b5563; }
#hintLabel { color: #6b7280; font-size: 9pt; }
#summaryBox {
    background: #ffffff;
    border: 1px solid #e1e5ee;
    border-radius: 10px;
    padding: 12px;
}
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {
    background: #ffffff;
    border: 1px solid #ccd2dd;
    border-radius: 6px;
    padding: 6px 8px;
    selection-background-color: #d6001c;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus {
    border: 1px solid #d6001c;
}
QGroupBox {
    border: 1px solid #e1e5ee;
    border-radius: 8px;
    margin-top: 12px;
    padding: 14px 10px 10px 10px;
    background: #ffffff;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
}
QPushButton {
    background: #ffffff;
    border: 1px solid #c6ccd8;
    border-radius: 6px;
    padding: 7px 14px;
}
QPushButton:hover { border-color: #d6001c; }
QPushButton:disabled { color: #9aa1ad; }
QPushButton#primaryButton {
    background: #d6001c;
    color: #ffffff;
    border: none;
    font-weight: 700;
    padding: 9px 18px;
}
QPushButton#primaryButton:hover { background: #b80018; }
QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }
QToolTip { background: #202733; color: #ffffff; border: none; padding: 5px; }
"""


class SetupWizard(QWizard):
    def __init__(self) -> None:
        super().__init__(None)
        self.config: Config = load_config()
        self.secrets = SecretStore()

        self.setWindowTitle("HH Auto Agent — настройка")
        self.setWizardStyle(QWizard.WizardStyle.ModernStyle)
        self.setOption(QWizard.WizardOption.NoBackButtonOnStartPage, True)
        self.setOption(QWizard.WizardOption.HaveHelpButton, False)
        self.setMinimumSize(1040, 720)
        self.resize(1180, 780)

        self.page_hh = HhKeysPage(self)
        self.page_deepseek = DeepSeekPage(self)
        self.page_mail = MailPage(self)
        self.page_resume = ResumeSearchPage(self)
        self.page_finish = FinishPage(self)
        for page in (
            self.page_hh,
            self.page_deepseek,
            self.page_mail,
            self.page_resume,
            self.page_finish,
        ):
            self.addPage(page)

        self.setButtonText(QWizard.WizardButton.BackButton, "Назад")
        self.setButtonText(QWizard.WizardButton.NextButton, "Далее")
        self.setButtonText(QWizard.WizardButton.FinishButton, "Сохранить и запустить")
        self.setButtonText(QWizard.WizardButton.CancelButton, "Отмена")
        self.setStyleSheet(STYLESHEET)

    # ------------------------------------------------------------------ hh helpers
    def make_hh_client(self) -> HHClient:
        page = self.page_hh
        return HHClient(
            client_id=page.client_id.text().strip(),
            client_secret=page.client_secret.text().strip(),
            access_token=self.secrets.get(HH_ACCESS_TOKEN),
            refresh_token=self.secrets.get(HH_REFRESH_TOKEN),
            token_expires_at=int(self.config.get_in("hh.token_expires_at", 0) or 0),
            user_agent=str(self.config.get_in("hh.user_agent", "")),
        )

    def store_hh_tokens(self, client: HHClient) -> None:
        if client.access_token:
            self.secrets.set(HH_ACCESS_TOKEN, client.access_token)
        if client.refresh_token:
            self.secrets.set(HH_REFRESH_TOKEN, client.refresh_token)
        self.config.set_in("hh.token_expires_at", int(client.token_expires_at or 0))
        save_config(self.config)

    def save_hh_settings(self, client_id: str, client_secret: str, redirect: str) -> None:
        self.config.set_in("hh.client_id", client_id)
        self.config.set_in("hh.redirect_uri", redirect)
        self.secrets.set(HH_CLIENT_SECRET, client_secret)
        save_config(self.config)

    def save_config(self, config: dict) -> None:
        save_config(config)
        self.config = config if isinstance(config, Config) else Config(config)

    # ------------------------------------------------------------------ persist
    def persist(self) -> Config:
        config = self.config
        hh = self.page_hh
        deepseek = self.page_deepseek
        mail = self.page_mail
        resume = self.page_resume

        api_key = deepseek.api_key.text().strip()
        mail_password = mail.password.text()
        resume_id = resume.resume_id()
        api_mode = bool(getattr(hh, "use_api", None) and hh.use_api.isChecked())
        errors: list[str] = []
        if not api_key:
            errors.append("Не заполнен DeepSeek API Key.")
        if not mail_password:
            errors.append("Не заполнен пароль для внешних приложений почты.")
        if api_mode and not resume_id:
            errors.append("Не выбран resume-ID hh.ru (нужен для API-режима).")
        if errors:
            raise ValueError("\n".join(errors))

        config.set_in("search.source", "api" if api_mode else "web")
        config.set_in("hh.client_id", hh.client_id.text().strip())
        config.set_in("hh.redirect_uri", hh.redirect_uri.text().strip())
        config.set_in("hh.resume_id", resume_id)
        config.set_in("hh.resume_title", resume.resume_title())

        config.set_in("deepseek.model", deepseek.model.currentText().strip())
        config.set_in(
            "deepseek.base_url",
            deepseek.base_url.text().strip() or "https://api.deepseek.com",
        )
        config.set_in("deepseek.relevance_threshold", resume.threshold.value())

        prompt_text = deepseek.system_prompt.toPlainText().strip()
        config.set_in(
            "deepseek.system_prompt",
            "" if prompt_text == SYSTEM_PROMPT.strip() else prompt_text,
        )
        config.set_in(
            "deepseek.extra_instructions",
            deepseek.extra_instructions.toPlainText().strip(),
        )

        config.set_in("mail.provider", str(mail.provider.currentData()))
        config.set_in("mail.email", mail.email.text().strip())
        config.set_in("mail.smtp_host", mail.smtp_host.text().strip())
        config.set_in("mail.smtp_port", mail.smtp_port.value())
        config.set_in("mail.smtp_ssl", mail.smtp_ssl.isChecked())
        config.set_in("mail.imap_host", mail.imap_host.text().strip())
        config.set_in("mail.imap_port", mail.imap_port.value())
        config.set_in("mail.imap_folder", mail.imap_folder.text().strip() or "INBOX")
        config.set_in("mail.mode", resume.mode())

        config.set_in("resume.base_text", resume.base_text.toPlainText().strip())
        config.set_in("resume.source_file", getattr(resume, "source_file", ""))

        config.set_in("search.text", resume.search_text.text().strip())
        config.set_in("search.area", parse_list(resume.area.text()))
        config.set_in("search.metro", parse_list(resume.metro.text()))
        config.set_in("search.metro_area", resume.metro_area.text().strip())
        config.set_in("search.salary", resume.salary.value() or None)
        config.set_in("search.only_with_salary", resume.only_with_salary.isChecked())
        config.set_in("search.experience", str(resume.experience.currentData() or ""))
        config.set_in("search.stop_words_title", parse_list(resume.stop_title.text()))
        config.set_in(
            "search.stop_words_description", parse_list(resume.stop_description.text())
        )
        config.set_in("search.pages", resume.pages.value())
        config.set_in("search.per_page", resume.per_page.value())
        config.set_in("search.max_per_run", resume.max_per_run.value())
        config.set_in("scheduler.interval_minutes", self.page_finish.interval.value())

        self.secrets.set(HH_CLIENT_SECRET, hh.client_secret.text().strip())
        self.secrets.set(DEEPSEEK_API_KEY, api_key)
        self.secrets.set(MAIL_PASSWORD, mail_password)

        superjob_key = self.page_finish.superjob_app_id.text().strip()
        self.secrets.set(SUPERJOB_APP_ID, superjob_key)
        config.set_in("superjob.enabled", self.page_finish.superjob_enabled.isChecked())
        config.set_in("superjob.app_id", "")
        config.set_in("import.email_links", self.page_finish.import_email.isChecked())
        config.set_in(
            "import.browser_fallback", self.page_finish.import_browser.isChecked()
        )

        save_config(config)
        self.config = config
        return config


def create_wizard() -> SetupWizard:
    return SetupWizard()
