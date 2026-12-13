"""Base wizard page: screenshot/instructions on the left, form on the right."""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
    QWizardPage,
)

from src.core.paths import guides_dir

GUIDE_HINTS = {
    "hh_oauth": (
        "Зарегистрируйте приложение на dev.hh.ru/admin, укажите Redirect URI "
        "http://localhost:8989/callback, затем скопируйте Client ID и Client Secret "
        "и нажмите «Авторизоваться»."
    ),
    "deepseek_key": (
        "Ключ создаётся на platform.deepseek.com → API keys. Пополните баланс: "
        "без него генерация сопроводительных писем работать не будет."
    ),
    "mail_app_password": (
        "Включите IMAP/SMTP и создайте пароль для внешних приложений. "
        "Обычный пароль почты не подойдёт — используйте только app-password."
    ),
    "resume_search": (
        "Выберите опубликованное резюме hh.ru и настройте фильтры. "
        "Локальный файл резюме даёт нейросети больше контекста для письма."
    ),
    "finish_scheduler": (
        "Задайте интервал и при необходимости создайте задачу в Планировщике "
        "заданий Windows. Права администратора не требуются."
    ),
}


def guide_pixmap(key: str, width: int = 350, height: int = 470) -> QPixmap:
    for extension in ("png", "jpg", "jpeg"):
        path: Path = guides_dir() / f"{key}.{extension}"
        if path.exists():
            pixmap = QPixmap(str(path))
            if not pixmap.isNull():
                return pixmap
    return _placeholder(key, width, height)


def _placeholder(key: str, width: int, height: int) -> QPixmap:
    pixmap = QPixmap(width, height)
    pixmap.fill(QColor("#eef1f6"))
    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#b9c2d0"), 2, Qt.PenStyle.DashLine))
        painter.drawRoundedRect(2, 2, width - 4, height - 4, 14, 14)

        painter.setPen(QColor("#2f3742"))
        title_font = QFont("Segoe UI", 13)
        title_font.setBold(True)
        painter.setFont(title_font)
        painter.drawText(
            QRect(24, 48, width - 48, 70),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
            "Скриншот-инструкция",
        )

        painter.setPen(QColor("#5b6472"))
        body_font = QFont("Segoe UI", 10)
        painter.setFont(body_font)
        painter.drawText(
            QRect(28, 150, width - 56, 200),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
            "Положите изображение в папку:\n\n"
            f"assets/guides/{key}.png\n\n"
            "Если файла нет, будет показана эта заглушка. "
            "Рекомендуемый размер: 800×1100 px.",
        )

        painter.setPen(QPen(QColor("#d6001c"), 3))
        painter.drawLine(width // 2 - 30, height - 70, width // 2 + 30, height - 70)
        painter.drawLine(width // 2, height - 100, width // 2, height - 40)
    finally:
        painter.end()
    return pixmap


class GuidePage(QWizardPage):
    def __init__(self, wizard, guide_key: str, guide_title: str) -> None:
        super().__init__(wizard)
        self.wiz = wizard
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(16)

        panel = QFrame()
        panel.setObjectName("guidePanel")
        panel.setFixedWidth(386)
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(16, 16, 16, 16)
        panel_layout.setSpacing(10)

        image = QLabel()
        image.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        image.setPixmap(
            guide_pixmap(guide_key).scaled(
                350,
                470,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        caption = QLabel(guide_title)
        caption.setObjectName("guideCaption")
        caption.setWordWrap(True)
        hint = QLabel(GUIDE_HINTS.get(guide_key, ""))
        hint.setObjectName("guideHint")
        hint.setWordWrap(True)
        panel_layout.addWidget(image)
        panel_layout.addWidget(caption)
        panel_layout.addWidget(hint)
        panel_layout.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setObjectName("formScroll")
        container = QWidget()
        self.form = QVBoxLayout(container)
        self.form.setContentsMargins(6, 6, 16, 6)
        self.form.setSpacing(12)
        scroll.setWidget(container)

        outer.addWidget(panel)
        outer.addWidget(scroll, 1)

    def add_heading(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("sectionHeading")
        label.setWordWrap(True)
        self.form.addWidget(label)
        return label

    def add_info(self, html: str) -> QLabel:
        label = QLabel(html)
        label.setWordWrap(True)
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setOpenExternalLinks(True)
        label.setObjectName("infoLabel")
        self.form.addWidget(label)
        return label

    def add_widget(self, widget: QWidget) -> QWidget:
        self.form.addWidget(widget)
        return widget

    def add_stretch(self) -> None:
        self.form.addStretch(1)
