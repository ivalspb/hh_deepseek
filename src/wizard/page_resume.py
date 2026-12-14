"""Step 4 — resume selection, local resume file, search filters and mode."""
from __future__ import annotations

from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
)

from src.core.resume_parser import ResumeParseError, extract_text
from src.wizard.async_utils import run_async
from src.wizard.guide_page import GuidePage
from src.wizard.widgets import (
    button,
    button_row,
    hint_label,
    set_status,
    status_label,
)

EXPERIENCE_CHOICES = [
    ("Любой опыт", ""),
    ("Без опыта", "noExperience"),
    ("От 1 до 3 лет", "between1And3"),
    ("От 3 до 6 лет", "between3And6"),
    ("Более 6 лет", "moreThan6"),
]


class ResumeSearchPage(GuidePage):
    def __init__(self, wizard) -> None:
        super().__init__(wizard, "resume_search", "Шаг 4. Резюме и критерии поиска")
        self.wiz = wizard
        config = wizard.config

        # ---------------------------------------------------------- resume
        self.add_heading("Резюме для откликов")
        self.add_info(
            "Выберите опубликованное резюме из профиля hh.ru — именно его ID "
            "отправляется вместе с откликом. Дополнительно можно загрузить файл "
            "резюме: его текст уйдёт нейросети как контекст для более точных писем."
        )
        self.resume_combo = QComboBox()
        self.resume_combo.setEditable(True)
        self.resume_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.resume_combo.setMinimumWidth(420)
        saved_resume = str(config.get_in("hh.resume_id", "")).strip()
        if saved_resume:
            self.resume_combo.addItem(
                f"{config.get_in('hh.resume_title', 'Сохранённое резюме')} — {saved_resume}",
                saved_resume,
            )
        self.load_resumes_button = button("Загрузить мои резюме с hh.ru")
        self.load_resumes_button.clicked.connect(self._load_resumes)
        self.form.addWidget(button_row(self.resume_combo, self.load_resumes_button))
        self.resumes_status = status_label()
        self.form.addWidget(self.resumes_status)
        self.form.addWidget(
            hint_label(
                "Если список не загрузился, можно вставить resume-ID вручную "
                "(он виден в ссылке резюме на hh.ru)."
            )
        )

        self.file_button = button("Загрузить файл резюме (PDF/DOCX/TXT)")
        self.file_button.clicked.connect(self._pick_file)
        self.source_file = str(config.get_in("resume.source_file", ""))
        self.file_label = QLabel(self.source_file or "Файл не выбран")
        self.file_label.setWordWrap(True)
        self.file_label.setObjectName("hintLabel")
        self.form.addWidget(button_row(self.file_button, self.file_label))

        self.base_text = QPlainTextEdit()
        self.base_text.setPlaceholderText(
            "Текст резюме для контекста нейросети. Можно вставить вручную."
        )
        self.base_text.setPlainText(str(config.get_in("resume.base_text", "")))
        self.base_text.setMaximumHeight(170)
        self.form.addWidget(self.base_text)
        self.base_text.textChanged.connect(self.completeChanged.emit)
        self.resume_combo.currentTextChanged.connect(self.completeChanged.emit)

        # ---------------------------------------------------------- filters
        self.add_heading("Фильтры поиска")
        self.search_text = QLineEdit(str(config.get_in("search.text", "")))
        self.search_text.setPlaceholderText("Например: Python разработчик FastAPI")
        self.area = QLineEdit(", ".join(config.get_in("search.area", []) or []))
        self.area.setPlaceholderText("Название или код: Санкт-Петербург / 2, Москва / 1")
        self.metro = QLineEdit(", ".join(config.get_in("search.metro", []) or []))
        self.metro.setPlaceholderText("Станции метро: Рыбацкое, Обухово (города с метро)")
        self.metro_area = QLineEdit(str(config.get_in("search.metro_area", "")))
        self.metro_area.setPlaceholderText("Необязательно: город для метро (Санкт-Петербург / 2)")
        self.salary = QSpinBox()
        self.salary.setRange(0, 2_000_000)
        self.salary.setSingleStep(10_000)
        self.salary.setSpecialValueText("Не важна")
        self.salary.setValue(int(config.get_in("search.salary", 0) or 0))
        self.salary.setSuffix(" ₽")
        self.only_with_salary = QCheckBox("Только вакансии с указанной зарплатой")
        self.only_with_salary.setChecked(bool(config.get_in("search.only_with_salary", False)))
        self.experience = QComboBox()
        for title, value in EXPERIENCE_CHOICES:
            self.experience.addItem(title, value)
        saved_experience = str(config.get_in("search.experience", ""))
        exp_index = self.experience.findData(saved_experience)
        self.experience.setCurrentIndex(exp_index if exp_index >= 0 else 0)
        self.stop_title = QLineEdit(
            ", ".join(config.get_in("search.stop_words_title", []) or [])
        )
        self.stop_title.setPlaceholderText("Например: стажёр, продажи, 1С")
        self.stop_description = QLineEdit(
            ", ".join(config.get_in("search.stop_words_description", []) or [])
        )
        self.stop_description.setPlaceholderText("Например: без оплаты, офис 24/7")

        filters = QFormLayout()
        filters.setHorizontalSpacing(14)
        filters.setVerticalSpacing(10)
        filters.addRow("Поисковый запрос", self.search_text)
        filters.addRow("Регионы (area)", self.area)
        filters.addRow("Станции метро", self.metro)
        filters.addRow("Город для метро", self.metro_area)
        filters.addRow("Зарплата от", self.salary)
        filters.addRow("", self.only_with_salary)
        filters.addRow("Опыт", self.experience)
        filters.addRow("Стоп-слова в названии", self.stop_title)
        filters.addRow("Стоп-слова в описании", self.stop_description)
        self.form.addLayout(filters)
        self.form.addWidget(
            hint_label(
                "Город для метро необязателен: если пусто, берётся первый регион из "
                "«Регионы (area)». Названия станций и города разрешаются автоматически."
            )
        )

        limits = QFormLayout()
        self.pages = QSpinBox()
        self.pages.setRange(1, 20)
        self.pages.setValue(int(config.get_in("search.pages", 2) or 2))
        self.per_page = QSpinBox()
        self.per_page.setRange(1, 100)
        self.per_page.setValue(int(config.get_in("search.per_page", 20) or 20))
        self.max_per_run = QSpinBox()
        self.max_per_run.setRange(1, 100)
        self.max_per_run.setValue(int(config.get_in("search.max_per_run", 10) or 10))
        self.threshold = QSpinBox()
        self.threshold.setRange(0, 10)
        self.threshold.setSuffix(" / 10")
        self.threshold.setValue(int(config.get_in("deepseek.relevance_threshold", 6) or 6))
        limits.addRow("Страниц поиска", self.pages)
        limits.addRow("Вакансий на странице", self.per_page)
        limits.addRow("Новых вакансий за запуск", self.max_per_run)
        limits.addRow("Минимальная релевантность", self.threshold)
        self.form.addLayout(limits)

        # ---------------------------------------------------------- mode
        self.add_heading("Режим отправки откликов")
        mode_box = QGroupBox("Как отправлять отклики")
        mode_layout = QVBoxLayout(mode_box)
        self.mode_confirm = QRadioButton(
            "С подтверждением по Email — письмо с черновиком приходит на ваш ящик"
        )
        self.mode_auto = QRadioButton(
            "Автоматически — отклики уходят сразу, с паузами 15–45 секунд"
        )
        self.mode_group = QButtonGroup(self)
        self.mode_group.addButton(self.mode_confirm)
        self.mode_group.addButton(self.mode_auto)
        if str(config.get_in("mail.mode", "confirm")) == "auto":
            self.mode_auto.setChecked(True)
        else:
            self.mode_confirm.setChecked(True)
        self.mode_note = QLabel()
        self.mode_note.setWordWrap(True)
        self.mode_note.setObjectName("hintLabel")
        self.mode_auto.toggled.connect(self._update_mode_note)
        mode_layout.addWidget(self.mode_confirm)
        mode_layout.addWidget(self.mode_auto)
        mode_layout.addWidget(self.mode_note)
        self.form.addWidget(mode_box)
        self._update_mode_note()
        self.add_stretch()
        self.completeChanged.emit()

    # ------------------------------------------------------------------ helpers
    def _update_mode_note(self) -> None:
        if self.mode_auto.isChecked():
            self.mode_note.setText(
                "Внимание: отклики будут отправляться без вашего участия. "
                "Проверьте фильтры и порог релевантности. Между откликами "
                "выдерживается случайная пауза 15–45 секунд."
            )
        else:
            self.mode_note.setText(
                "Безопасный режим: агент пришлёт черновик письма на вашу почту. "
                "Ответьте «Да» или «Ок», чтобы отправить отклик, либо «Нет», "
                "чтобы пропустить вакансию."
            )

    def resume_id(self) -> str:
        import re

        text = self.resume_combo.currentText().strip()
        index = self.resume_combo.findText(text)
        if index >= 0:
            data = self.resume_combo.itemData(index)
            if data:
                return str(data)
        match = re.search(r"[0-9a-fA-F]{10,}", text)
        return match.group(0) if match else ""

    def resume_title(self) -> str:
        text = self.resume_combo.currentText().strip()
        return text.split(" — ")[0].strip() if text else ""

    def mode(self) -> str:
        return "auto" if self.mode_auto.isChecked() else "confirm"

    def isComplete(self) -> bool:  # noqa: N802 - Qt API
        api_mode = bool(
            getattr(self.wiz.page_hh, "use_api", None)
            and self.wiz.page_hh.use_api.isChecked()
        )
        if api_mode:
            return bool(self.resume_id())
        return bool(self.resume_id() or self.base_text.toPlainText().strip())

    # ------------------------------------------------------------------ actions
    def _pick_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Выберите файл резюме",
            "",
            "Резюме (*.pdf *.docx *.txt *.md);;Все файлы (*.*)",
        )
        if not path:
            return
        try:
            text = extract_text(path)
        except ResumeParseError as exc:
            QMessageBox.warning(self, "Импорт резюме", str(exc))
            return
        self.base_text.setPlainText(text)
        self.source_file = path
        self.file_label.setText(f"Загружено: {path} ({len(text)} символов)")
        self.completeChanged.emit()

    def _load_resumes(self) -> None:
        self.load_resumes_button.setEnabled(False)
        set_status(self.resumes_status, "Загружаю резюме из профиля hh.ru…", "info")

        def work():
            client = self.wiz.make_hh_client()
            client.ensure_token()
            return client, client.my_resumes()

        def done(result) -> None:
            client, resumes = result
            self.wiz.store_hh_tokens(client)
            self.load_resumes_button.setEnabled(True)
            current = self.resume_id()
            self.resume_combo.clear()
            for item in resumes:
                if not isinstance(item, dict) or not item.get("id"):
                    continue
                title = str(item.get("title") or "Без названия")
                status = item.get("status") or {}
                label = f"{title} — {item['id']}"
                if isinstance(status, dict) and status.get("name"):
                    label += f" [{status['name']}]"
                self.resume_combo.addItem(label, str(item["id"]))
            if current and self.resume_combo.findData(current) < 0:
                self.resume_combo.addItem(f"Сохранённое резюме — {current}", current)
            if current:
                index = self.resume_combo.findData(current)
                if index >= 0:
                    self.resume_combo.setCurrentIndex(index)
            if resumes:
                set_status(
                    self.resumes_status,
                    f"Загружено резюме: {len(resumes)}. Выберите подходящее.",
                    "ok",
                )
            else:
                set_status(
                    self.resumes_status,
                    "В профиле hh.ru нет резюме. Создайте и опубликуйте резюме на hh.ru.",
                    "warn",
                )
            self.completeChanged.emit()

        def failed(message: str) -> None:
            self.load_resumes_button.setEnabled(True)
            set_status(
                self.resumes_status,
                f"Не удалось загрузить резюме: {message}. Можно вставить resume-ID вручную.",
                "error",
            )

        run_async(self, work, done, failed)
