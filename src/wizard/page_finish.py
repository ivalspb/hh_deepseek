"""Step 5 — finish, save settings and register the Windows scheduled task."""
from __future__ import annotations

import html

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QCheckBox, QFormLayout, QLabel, QMessageBox, QSpinBox

from src.core import paths, scheduler
from src.core.secrets import SUPERJOB_APP_ID
from src.core.settings import validate_config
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


class FinishPage(GuidePage):
    def __init__(self, wizard) -> None:
        super().__init__(wizard, "finish_scheduler", "Шаг 5. Завершение и автозагрузка")
        self.wiz = wizard
        config = wizard.config

        self.add_heading("Готово к работе")
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        self.summary.setObjectName("summaryBox")
        self.form.addWidget(self.summary)

        self.add_heading("Автозапуск фонового воркера")
        self.interval = QSpinBox()
        self.interval.setRange(15, 1440)
        self.interval.setSuffix(" мин")
        self.interval.setValue(int(config.get_in("scheduler.interval_minutes", 60) or 60))
        self.task_checkbox = QCheckBox(
            "Добавить в Планировщик заданий Windows (запуск от текущего пользователя)"
        )
        self.task_checkbox.setChecked(bool(config.get_in("scheduler.enabled", False)))
        form = QFormLayout()
        form.addRow("Проверять новые вакансии каждые", self.interval)
        self.form.addLayout(form)
        self.form.addWidget(self.task_checkbox)
        self.add_info(
            "Задача создаётся через <code>schtasks</code> без прав администратора и "
            "запускает <code>--worker</code> в фоне. Если Планировщик недоступен "
            "(например, при запуске из исходников в Linux), настройку можно включить позже."
        )

        self.scheduler_status = status_label()
        self.form.addWidget(self.scheduler_status)
        open_log = button("Открыть папку с логами")
        open_log.clicked.connect(
            lambda: open_external(str(paths.app_data_dir().resolve()))
        )
        self.form.addWidget(button_row(open_log))
        self.add_info(
            f"Данные приложения: <code>{paths.app_data_dir()}</code><br>"
            f"Лог воркера: <code>{paths.log_path()}</code><br>"
            f"История откликов: <code>{paths.db_path()}</code>"
        )

        self.add_heading("Дополнительные источники и импорт")
        self.superjob_enabled = QCheckBox("Искать вакансии на SuperJob (второй источник)")
        self.superjob_enabled.setChecked(bool(config.get_in("superjob.enabled", False)))
        self.superjob_app_id = password_edit("Secret key (X-Api-App-Id)")
        self.superjob_app_id.setText(
            wizard.secrets.get(SUPERJOB_APP_ID)
            or str(config.get_in("superjob.app_id", ""))
        )
        self.form.addWidget(self.superjob_enabled)
        sj_form = QFormLayout()
        sj_form.addRow("SuperJob App ID", self.superjob_app_id)
        sj_form.addRow("", reveal_checkbox(self.superjob_app_id))
        self.form.addLayout(sj_form)
        self.add_info(
            "SuperJob-приложение регистрируется на "
            "<a href='https://api.superjob.ru/'>api.superjob.ru</a>; ключ хранится "
            "в Windows Credential Manager. Вакансии SuperJob приходят письмом для "
            "<b>ручного</b> отклика."
        )

        self.import_email = QCheckBox(
            "Импортировать вакансии из писем (переслать с телефона на свой ящик)"
        )
        self.import_email.setChecked(bool(config.get_in("import.email_links", True)))
        self.import_browser = QCheckBox(
            "Дочитывать JS-страницы через Playwright (используется Edge)"
        )
        self.import_browser.setChecked(bool(config.get_in("import.browser_fallback", True)))
        self.form.addWidget(self.import_email)
        self.form.addWidget(self.import_browser)
        self.add_info(
            "Playwright опционален: <code>pip install -r requirements-optional.txt</code>. "
            "Без него используется обычный HTTP-разбор."
        )
        self.add_stretch()

    def initializePage(self) -> None:  # noqa: N802 - Qt API
        self.summary.setText(self._summary_html())

    def _summary_html(self) -> str:
        page = self.wiz.page_resume
        mail = self.wiz.page_mail
        deepseek = self.wiz.page_deepseek
        mode = "автоматически" if page.mode() == "auto" else "с подтверждением по Email"
        resume = html.escape(page.resume_id() or "не выбрано")
        search = html.escape(page.search_text.text().strip() or "(все вакансии)")
        email = html.escape(mail.email.text().strip())
        model = html.escape(deepseek.model.currentText())
        threshold = page.threshold.value()
        return (
            "<table cellspacing='4'>"
            f"<tr><td><b>Резюме hh.ru:</b></td><td>{resume}</td></tr>"
            f"<tr><td><b>Поиск:</b></td><td>{search}</td></tr>"
            f"<tr><td><b>Порог релевантности:</b></td><td>{threshold}/10</td></tr>"
            f"<tr><td><b>Режим отправки:</b></td><td>{mode}</td></tr>"
            f"<tr><td><b>Почта:</b></td><td>{email}</td></tr>"
            f"<tr><td><b>Модель:</b></td><td>{model}</td></tr>"
            "</table>"
        )

    def validatePage(self) -> bool:  # noqa: N802 - Qt API
        try:
            config = self.wiz.persist()
        except ValueError as exc:
            QMessageBox.warning(self, "Проверьте настройки", str(exc))
            return False
        except Exception as exc:
            QMessageBox.critical(
                self, "Не удалось сохранить настройки", f"Ошибка записи конфигурации: {exc}"
            )
            return False

        errors = validate_config(config)
        if errors:
            QMessageBox.warning(self, "Проверьте настройки", "\n".join(errors))
            return False

        interval = self.interval.value()
        task_name = str(config.get_in("scheduler.task_name", "HHAutoAgent"))
        want_task = self.task_checkbox.isChecked()
        config.set_in("scheduler.interval_minutes", interval)
        try:
            if want_task:
                if not scheduler.is_supported():
                    set_status(
                        self.scheduler_status,
                        "Автозагрузка доступна только в Windows. Настройки сохранены без задачи.",
                        "warn",
                    )
                    config.set_in("scheduler.enabled", False)
                else:
                    scheduler.create_task(
                        paths.worker_command(), interval, task_name
                    )
                    config.set_in("scheduler.enabled", True)
                    set_status(
                        self.scheduler_status,
                        f"Задача «{task_name}» создана: каждые {interval} мин.",
                        "ok",
                    )
            else:
                if scheduler.is_supported() and scheduler.task_exists(task_name):
                    scheduler.delete_task(task_name)
                config.set_in("scheduler.enabled", False)
        except scheduler.SchedulerError as exc:
            config.set_in("scheduler.enabled", False)
            set_status(
                self.scheduler_status,
                f"Не удалось настроить Планировщик: {exc}. Настройки сохранены.",
                "error",
            )
            QMessageBox.warning(
                self,
                "Планировщик заданий",
                f"{exc}\n\nНастройки приложения сохранены, но автозапуск не включён.",
            )
        self.wiz.save_config(config)
        self.wiz.config = config
        return True
