"""Application icon drawn at runtime (no binary assets required)."""
from __future__ import annotations

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap

STATUS_LABELS = {
    "new": "Новинка",
    "processing": "В обработке",
    "queued": "Ждёт подтверждения",
    "applied": "Отклик отправлен",
    "declined": "Отклонена",
    "failed": "Ошибка",
    "skipped_relevance": "Пропущена (релевантность)",
    "skipped_stopword": "Пропущена (стоп-слово)",
}

STATUS_COLORS = {
    "applied": "#1a7f37",
    "queued": "#a15c00",
    "failed": "#c62828",
    "declined": "#6b7280",
    "skipped_relevance": "#6b7280",
    "skipped_stopword": "#6b7280",
}


def status_text(status: str) -> str:
    return STATUS_LABELS.get(status, status or "—")


def app_icon(size: int = 64) -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#d6001c"))
        radius = size // 5
        painter.drawRoundedRect(QRect(0, 0, size, size), radius, radius)
        painter.setPen(QColor("#ffffff"))
        font = QFont("Segoe UI", max(10, size // 3))
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(
            QRect(0, 0, size, size),
            Qt.AlignmentFlag.AlignCenter,
            "HH",
        )
    finally:
        painter.end()
    return QIcon(pixmap)
