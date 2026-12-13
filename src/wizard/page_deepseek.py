"""Step 2 — DeepSeek API key, model and balance check."""
from __future__ import annotations

from PyQt6.QtWidgets import QComboBox, QFormLayout, QLineEdit, QPlainTextEdit

from src.core.deepseek_client import SYSTEM_PROMPT, DeepSeekClient
from src.core.secrets import DEEPSEEK_API_KEY
from src.wizard.async_utils import run_async
from src.wizard.guide_page import GuidePage
from src.wizard.widgets import (
    button,
    button_row,
    open_external,
    password_edit,
    reveal_checkbox,
    set_status,
    status_label,
)


class DeepSeekPage(GuidePage):
    def __init__(self, wizard) -> None:
        super().__init__(wizard, "deepseek_key", "Шаг 2. DeepSeek API")
        self.wiz = wizard
        config = wizard.config

        self.add_heading("Ключ DeepSeek")
        self.add_info(
            "1. Откройте <a href='https://platform.deepseek.com/api_keys'>"
            "platform.deepseek.com/api_keys</a> и войдите.<br>"
            "2. Создайте API key и скопируйте его (показывается один раз).<br>"
            "3. Пополните баланс в разделе Billing — без баланса генерация писем "
            "не работает.<br>"
            "4. Вставьте ключ ниже и нажмите «Проверить ключ».<br>"
            "Ключ хранится только в Windows Credential Manager."
        )
        open_button = button("Открыть platform.deepseek.com")
        open_button.clicked.connect(lambda: open_external("https://platform.deepseek.com"))
        self.add_widget(button_row(open_button))

        self.api_key = password_edit("sk-…")
        self.api_key.setText(wizard.secrets.get(DEEPSEEK_API_KEY) or "")

        self.model = QComboBox()
        self.model.setEditable(True)
        models = ["deepseek-chat", "deepseek-reasoner"]
        saved_model = str(config.get_in("deepseek.model", "deepseek-chat"))
        if saved_model and saved_model not in models:
            models.append(saved_model)
        self.model.addItems(models)
        self.model.setCurrentText(saved_model or "deepseek-chat")

        self.base_url = QLineEdit(
            str(config.get_in("deepseek.base_url", "https://api.deepseek.com"))
        )

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        form.addRow("API Key", self.api_key)
        form.addRow("", reveal_checkbox(self.api_key))
        form.addRow("Модель", self.model)
        form.addRow("Base URL", self.base_url)
        self.form.addLayout(form)
        self.add_info(
            "По умолчанию используется <b>deepseek-chat</b> — быстрая и недорогая модель, "
            "достаточная для оценки релевантности и письма. "
            "<b>deepseek-reasoner</b> даёт более глубокий анализ, но медленнее и дороже. "
            "Base URL: <code>https://api.deepseek.com</code>."
        )

        self.check_button = button("Проверить ключ", primary=True)
        self.check_button.clicked.connect(self._check_key)
        self.add_widget(button_row(self.check_button))
        self.status = status_label()
        self.add_widget(self.status)

        self.add_heading("Промпты DeepSeek")
        self.add_info(
            "Системный промпт задаёт правила: что оценивать и как писать письмо. "
            "Меняйте осторожно — модель должна вернуть JSON с полями "
            "<code>relevance</code>, <code>cover_letter</code>, <code>resume_tips</code>. "
            "«Пожелания» дописываются к каждому запросу (тон, акценты, стоп-темы)."
        )
        saved_prompt = str(config.get_in("deepseek.system_prompt", "")).strip()
        self.system_prompt = QPlainTextEdit()
        self.system_prompt.setPlainText(saved_prompt or SYSTEM_PROMPT)
        self.system_prompt.setMinimumHeight(170)
        self.add_widget(self.system_prompt)

        reset_button = button("Сбросить промпт к стандартному")
        reset_button.clicked.connect(lambda: self.system_prompt.setPlainText(SYSTEM_PROMPT))
        self.add_widget(button_row(reset_button))

        self.add_info("Пожелания к письмам (необязательно):")
        self.extra_instructions = QPlainTextEdit()
        self.extra_instructions.setPlainText(
            str(config.get_in("deepseek.extra_instructions", ""))
        )
        self.extra_instructions.setMinimumHeight(70)
        self.extra_instructions.setPlaceholderText(
            "Например: писать по-деловому, подчёркивать опыт с FastAPI, не упоминать зарплату."
        )
        self.add_widget(self.extra_instructions)
        self.add_stretch()

        self.api_key.textChanged.connect(self.completeChanged.emit)
        self.model.currentTextChanged.connect(self.completeChanged.emit)

    def isComplete(self) -> bool:  # noqa: N802 - Qt API
        return bool(self.api_key.text().strip() and self.model.currentText().strip())

    def _check_key(self) -> None:
        key = self.api_key.text().strip()
        if not key:
            set_status(self.status, "Вставьте API Key DeepSeek.", "error")
            return
        self.check_button.setEnabled(False)
        set_status(self.status, "Проверяю ключ и баланс…", "info")

        def work():
            client = DeepSeekClient(
                key,
                base_url=self.base_url.text().strip() or "https://api.deepseek.com",
                model=self.model.currentText().strip() or "deepseek-chat",
            )
            return client.check_key()

        def done(result) -> None:
            self.check_button.setEnabled(True)
            ok, message = result
            set_status(self.status, message, "ok" if ok else "error")

        def failed(message: str) -> None:
            self.check_button.setEnabled(True)
            set_status(self.status, f"Ошибка проверки: {message}", "error")

        run_async(self, work, done, failed)
