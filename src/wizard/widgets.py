"""Reusable widgets and styling helpers for the setup wizard."""
from __future__ import annotations

from PyQt6.QtCore import QUrl, Qt
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
)

STATUS_COLORS = {
    "ok": "#1a7f37",
    "error": "#c62828",
    "warn": "#a15c00",
    "info": "#4b5563",
}


def password_edit(placeholder: str = "") -> QLineEdit:
    edit = QLineEdit()
    edit.setEchoMode(QLineEdit.EchoMode.Password)
    edit.setPlaceholderText(placeholder)
    edit.setClearButtonEnabled(True)
    return edit


def reveal_checkbox(edit: QLineEdit) -> QCheckBox:
    box = QCheckBox("Показать")
    box.toggled.connect(
        lambda checked: edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )
    )
    return box


def info_label(html: str) -> QLabel:
    label = QLabel(html)
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.RichText)
    label.setOpenExternalLinks(True)
    label.setObjectName("infoLabel")
    return label


def hint_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setObjectName("hintLabel")
    return label


def status_label() -> QLabel:
    label = QLabel("")
    label.setWordWrap(True)
    label.setMinimumHeight(38)
    label.setObjectName("statusLabel")
    return label


def set_status(label: QLabel, text: str, kind: str = "info") -> None:
    color = STATUS_COLORS.get(kind, STATUS_COLORS["info"])
    label.setStyleSheet(f"color: {color};")
    label.setText(text)


def button(text: str, primary: bool = False) -> QPushButton:
    widget = QPushButton(text)
    if primary:
        widget.setObjectName("primaryButton")
        widget.setCursor(widget.cursor())
    return widget


def button_row(*widgets: QWidget) -> QWidget:
    from PyQt6.QtWidgets import QHBoxLayout

    container = QWidget()
    layout = QHBoxLayout(container)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)
    for widget in widgets:
        layout.addWidget(widget)
    layout.addStretch(1)
    return container


def form_layout(parent: QWidget | None = None) -> QFormLayout:
    layout = QFormLayout(parent) if parent is not None else QFormLayout()
    layout.setLabelAlignment(layout.labelAlignment())
    layout.setHorizontalSpacing(14)
    layout.setVerticalSpacing(10)
    layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    return layout


def open_external(url: str) -> None:
    if url:
        QDesktopServices.openUrl(QUrl(url))
