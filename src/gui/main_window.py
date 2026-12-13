"""Main tray window: statistics, recent vacancies and manual worker runs."""
from __future__ import annotations

from datetime import datetime

from PyQt6.QtCore import QUrl, Qt
from PyQt6.QtGui import QColor, QDesktopServices
from PyQt6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.core import paths
from src.core.secrets import SecretStore
from src.core.settings import Config, load_config
from src.core.storage import Storage
from src.gui.icons import STATUS_COLORS, app_icon, status_text
from src.wizard.async_utils import run_async
from src.wizard.wizard import SetupWizard
from src.worker.runner import WorkerRunner

WINDOW_STYLE = """
QWidget { font-family: 'Segoe UI', Arial, sans-serif; font-size: 10pt; color: #202733; }
QMainWindow, #central { background: #f6f7fb; }
#appTitle { font-size: 20pt; font-weight: 700; }
#subtitle { color: #6b7280; }
#badge {
    background: #fff0f2; color: #d6001c; border: 1px solid #ffd0d6;
    border-radius: 12px; padding: 6px 12px; font-weight: 600;
}
#statCard { background: #ffffff; border: 1px solid #e3e7ef; border-radius: 10px; }
#statValue { font-size: 19pt; font-weight: 700; }
#statTitle { color: #6b7280; font-size: 9pt; }
#footer { color: #6b7280; font-size: 9pt; }
QPushButton {
    background: #ffffff; border: 1px solid #c6ccd8; border-radius: 6px;
    padding: 8px 14px;
}
QPushButton:hover { border-color: #d6001c; }
QPushButton:disabled { color: #9aa1ad; }
QPushButton#primaryButton {
    background: #d6001c; color: #ffffff; border: none; font-weight: 700;
    padding: 10px 20px;
}
QPushButton#primaryButton:hover { background: #b80018; }
QTableWidget {
    background: #ffffff; border: 1px solid #e3e7ef; border-radius: 10px;
    gridline-color: #eef1f6; alternate-background-color: #fafbfd;
}
QHeaderView::section {
    background: #f6f7fb; border: none; padding: 7px; font-weight: 600; color: #4b5563;
}
QTableWidget::item { padding: 4px; }
"""


class MainWindow(QMainWindow):
    def __init__(self, config: Config | None = None, secrets: SecretStore | None = None) -> None:
        super().__init__()
        self.config = config or load_config()
        self.secrets = secrets or SecretStore()
        self.storage = Storage(paths.db_path())
        self._running = False
        self._really_quit = False
        self.tray: QSystemTrayIcon | None = None
        self.stat_values: dict[str, QLabel] = {}

        self.setWindowTitle("HH Auto Agent")
        self.setWindowIcon(app_icon())
        self.resize(1080, 740)
        self.setStyleSheet(WINDOW_STYLE)
        self._build_ui()
        self._setup_tray()
        self.refresh()

    # ------------------------------------------------------------------ UI
    def _stat_card(self, key: str, label: str) -> QFrame:
        frame = QFrame()
        frame.setObjectName("statCard")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(2)
        value = QLabel("0")
        value.setObjectName("statValue")
        title = QLabel(label)
        title.setObjectName("statTitle")
        layout.addWidget(value)
        layout.addWidget(title)
        self.stat_values[key] = value
        return frame

    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(14)

        header = QHBoxLayout()
        titles = QVBoxLayout()
        title = QLabel("HH Auto Agent")
        title.setObjectName("appTitle")
        self.subtitle = QLabel("")
        self.subtitle.setObjectName("subtitle")
        titles.addWidget(title)
        titles.addWidget(self.subtitle)
        header.addLayout(titles)
        header.addStretch(1)
        self.mode_label = QLabel("")
        self.mode_label.setObjectName("badge")
        header.addWidget(self.mode_label)
        layout.addLayout(header)

        stats = QHBoxLayout()
        stats.setSpacing(12)
        for key, label in (
            ("total", "Всего вакансий"),
            ("applied", "Отклики"),
            ("pending", "Ждут подтверждения"),
            ("skipped", "Пропущено"),
            ("failed", "Ошибки"),
        ):
            stats.addWidget(self._stat_card(key, label), 1)
        layout.addLayout(stats)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.run_button = QPushButton("Найти вакансии и откликнуться")
        self.run_button.setObjectName("primaryButton")
        self.run_button.clicked.connect(self.run_worker)
        import_button = QPushButton("Добавить по ссылке")
        import_button.clicked.connect(self.import_by_url)
        settings_button = QPushButton("Настройки")
        settings_button.clicked.connect(self.open_settings)
        log_button = QPushButton("Открыть лог")
        log_button.clicked.connect(self.open_log)
        folder_button = QPushButton("Папка данных")
        folder_button.clicked.connect(self.open_data_dir)
        refresh_button = QPushButton("Обновить")
        refresh_button.clicked.connect(self.refresh)
        for widget in (
            self.run_button,
            import_button,
            settings_button,
            log_button,
            folder_button,
            refresh_button,
        ):
            actions.addWidget(widget)
        actions.addStretch(1)
        layout.addLayout(actions)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Обновлено", "Вакансия", "Работодатель", "Релевантность", "Статус"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.doubleClicked.connect(self._open_selected_vacancy)
        header_view = self.table.horizontalHeader()
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header_view.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table, 1)

        self.footer = QLabel("")
        self.footer.setObjectName("footer")
        self.footer.setWordWrap(True)
        layout.addWidget(self.footer)

    # ------------------------------------------------------------------ tray
    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = None
            return
        tray = QSystemTrayIcon(app_icon(), self)
        menu = QMenu(self)
        show_action = menu.addAction("Показать окно")
        show_action.triggered.connect(self.show_normal)
        run_action = menu.addAction("Запустить поиск сейчас")
        run_action.triggered.connect(self.run_worker)
        settings_action = menu.addAction("Настройки…")
        settings_action.triggered.connect(self.open_settings)
        menu.addSeparator()
        quit_action = menu.addAction("Выход")
        quit_action.triggered.connect(self.quit_app)
        tray.setContextMenu(menu)
        tray.setToolTip("HH Auto Agent — поиск вакансий и отклики")
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self.tray = tray

    def _on_tray_activated(self, reason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_normal()

    def show_normal(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def quit_app(self) -> None:
        self._really_quit = True
        if self.tray is not None:
            self.tray.hide()
        QApplication.quit()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self.tray is not None and not self._really_quit:
            event.ignore()
            self.hide()
            if not getattr(self, "_tray_hint_shown", False):
                self._tray_hint_shown = True
                self.tray.showMessage(
                    "HH Auto Agent",
                    "Приложение свёрнуто в трей и продолжит работать.",
                    QSystemTrayIcon.MessageIcon.Information,
                    4000,
                )
            return
        event.accept()
        if self.tray is None:
            QApplication.quit()

    # ------------------------------------------------------------------ data
    def refresh(self) -> None:
        self.config = load_config()
        stats = self.storage.stats()
        for key, label in self.stat_values.items():
            label.setText(str(stats.get(key, 0)))
        mode = str(self.config.get_in("mail.mode", "confirm"))
        if mode == "auto":
            self.mode_label.setText("Режим: автоматические отклики")
        else:
            self.mode_label.setText("Режим: подтверждение по почте")
        resume = str(self.config.get_in("hh.resume_title", "")).strip()
        if not resume:
            resume = str(self.config.get_in("hh.resume_id", "")).strip() or "резюме не выбрано"
        email = str(self.config.get_in("mail.email", "")).strip() or "почта не настроена"
        self.subtitle.setText(f"{resume} · {email}")
        interval = int(self.config.get_in("scheduler.interval_minutes", 60) or 60)
        autostart = "включён" if self.config.get_in("scheduler.enabled", False) else "выключен"
        self.footer.setText(
            f"Автозапуск: {autostart} (каждые {interval} мин). "
            f"Лог: {paths.log_path()} · База: {paths.db_path()}"
        )
        self._fill_table()

    @staticmethod
    def _format_ts(value: str) -> str:
        try:
            moment = datetime.fromisoformat(value)
            return moment.strftime("%d.%m %H:%M")
        except (TypeError, ValueError):
            return str(value or "")

    def _fill_table(self) -> None:
        rows = self.storage.recent_vacancies(100)
        self.table.setRowCount(len(rows))
        for row_index, vacancy in enumerate(rows):
            updated = QTableWidgetItem(self._format_ts(vacancy.get("updated_at", "")))
            name = QTableWidgetItem(str(vacancy.get("name") or "—"))
            tooltip_parts: list[str] = []
            if vacancy.get("cover_letter"):
                tooltip_parts.append(str(vacancy["cover_letter"]))
            if vacancy.get("tailored_resume"):
                tooltip_parts.append(
                    "Адаптированное резюме:\n" + str(vacancy["tailored_resume"])
                )
            if vacancy.get("clarifying_questions"):
                tooltip_parts.append(
                    "Вопросы к резюме:\n" + str(vacancy["clarifying_questions"])
                )
            if vacancy.get("resume_tips"):
                tooltip_parts.append("Советы по резюме:\n" + str(vacancy["resume_tips"]))
            if vacancy.get("error"):
                tooltip_parts.append("Ошибка: " + str(vacancy["error"]))
            if tooltip_parts:
                name.setToolTip("\n\n".join(tooltip_parts)[:2000])
            name.setData(Qt.ItemDataRole.UserRole, vacancy.get("url") or "")
            employer = QTableWidgetItem(str(vacancy.get("employer") or "—"))
            relevance_value = vacancy.get("relevance")
            relevance = QTableWidgetItem(
                f"{relevance_value}/10" if relevance_value is not None else "—"
            )
            status = QTableWidgetItem(status_text(str(vacancy.get("status") or "")))
            color = STATUS_COLORS.get(str(vacancy.get("status") or ""))
            if color:
                status.setForeground(QColor(color))
            self.table.setItem(row_index, 0, updated)
            self.table.setItem(row_index, 1, name)
            self.table.setItem(row_index, 2, employer)
            self.table.setItem(row_index, 3, relevance)
            self.table.setItem(row_index, 4, status)
        self.table.resizeRowsToContents()

    def _open_selected_vacancy(self, index) -> None:
        item = self.table.item(index.row(), 0)
        if item is None:
            return
        url = item.data(Qt.ItemDataRole.UserRole)
        if url:
            QDesktopServices.openUrl(QUrl(str(url)))

    # ------------------------------------------------------------------ actions
    def run_worker(self) -> None:
        if self._running:
            QMessageBox.information(self, "HH Auto Agent", "Поиск уже выполняется.")
            return
        self._running = True
        self.run_button.setEnabled(False)
        self.run_button.setText("Ищу вакансии…")
        self.refresh()
        self.config = load_config()
        runner = WorkerRunner(
            config=self.config, secrets=self.secrets, storage=self.storage
        )

        def work():
            return runner.run_once()

        def done(summary) -> None:
            self._running = False
            self.run_button.setEnabled(True)
            self.run_button.setText("Найти вакансии и откликнуться")
            self.refresh()
            text = summary.as_text()
            if self.tray is not None:
                self.tray.showMessage(
                    "HH Auto Agent",
                    text[:250],
                    QSystemTrayIcon.MessageIcon.Information,
                    6000,
                )
            if summary.errors:
                QMessageBox.warning(self, "Поиск завершён с ошибками", text)
            else:
                QMessageBox.information(self, "Поиск завершён", text)

        def failed(message: str) -> None:
            self._running = False
            self.run_button.setEnabled(True)
            self.run_button.setText("Найти вакансии и откликнуться")
            self.refresh()
            QMessageBox.critical(self, "Ошибка воркера", message)

        run_async(self, work, done, failed)

    def import_by_url(self) -> None:
        url, ok = QInputDialog.getText(
            self,
            "Добавить вакансию по ссылке",
            "Вставьте ссылку на вакансию (hh.ru, SuperJob и др.):",
        )
        if not ok or not url.strip():
            return
        target = url.strip()

        def work():
            runner = WorkerRunner(
                config=self.config, secrets=self.secrets, storage=self.storage
            )
            return runner.analyze_imported(target)

        def done(result) -> None:
            self.refresh()
            lines = [
                f"Вакансия: {result.get('name', '')}",
                f"Компания: {result.get('employer') or '—'}",
                f"Релевантность: {result.get('relevance')}/10",
            ]
            if result.get("error"):
                lines.append("Почта: " + str(result["error"]))
            QMessageBox.information(self, "Вакансия добавлена", "\n".join(lines))

        def failed(message: str) -> None:
            self.refresh()
            QMessageBox.critical(self, "Не удалось добавить вакансию", message)

        run_async(self, work, done, failed)

    def open_settings(self) -> None:
        self.config = load_config()
        wizard = SetupWizard()
        wizard.setWindowIcon(app_icon())
        if wizard.exec() == QDialog.DialogCode.Accepted:
            self.config = load_config()
            self.refresh()

    def open_log(self) -> None:
        target = paths.log_path()
        try:
            target.touch(exist_ok=True)
        except OSError:
            pass
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def open_data_dir(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.app_data_dir().resolve())))
