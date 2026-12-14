"""Step 1 — hh.ru application keys and OAuth authorization."""
from __future__ import annotations

import secrets as pysecrets
import webbrowser
from urllib.parse import urlparse

from PyQt6.QtWidgets import QCheckBox, QFormLayout, QLineEdit, QMessageBox

from src.core.oauth_server import OAuthCallbackServer, OAuthError
from src.core.secrets import HH_ACCESS_TOKEN, HH_CLIENT_SECRET, HH_REFRESH_TOKEN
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


class HhKeysPage(GuidePage):
    def __init__(self, wizard) -> None:
        super().__init__(wizard, "hh_oauth", "Шаг 1. Ключи и авторизация hh.ru")
        self.wiz = wizard
        config = wizard.config

        self.add_heading("Приложение hh.ru (сценарий BYOK)")
        self.use_api = QCheckBox(
            "Использовать API hh.ru (устаревший; нужна регистрация приложения)"
        )
        self.use_api.setChecked(str(config.get_in("search.source", "web")) == "api")
        self.add_widget(self.use_api)
        self.add_info(
            "<b>Для поиска по веб-выдаче и ручного отклика регистрация приложения "
            "НЕ требуется</b> — оставьте галочку снятой. Ключи и OAuth нужны только "
            "для режима API (search.source=api); авто-отклик соискателя через API закрыт."
        )
        self.add_info(
            "1. Откройте <a href='https://dev.hh.ru/admin'>dev.hh.ru/admin</a> и войдите.<br>"
            "2. Создайте приложение (тип «Веб-сайт» / Web).<br>"
            "3. В поле Redirect URI укажите <b>http://localhost:8989/callback</b>.<br>"
            "4. Скопируйте <b>Client ID</b> и <b>Client Secret</b> сюда.<br>"
            "5. Нажмите «Авторизоваться» — откроется браузер, токены сохранятся "
            "в системном хранилище паролей (Windows Credential Manager)."
        )
        admin_button = button("Открыть dev.hh.ru")
        admin_button.clicked.connect(lambda: open_external("https://dev.hh.ru/admin"))
        self.admin_button = admin_button
        self.add_widget(button_row(admin_button))

        self.client_id = QLineEdit(str(config.get_in("hh.client_id", "")))
        self.client_id.setPlaceholderText("Client ID приложения")
        self.client_secret = password_edit("Client Secret приложения")
        self.client_secret.setText(wizard.secrets.get(HH_CLIENT_SECRET) or "")
        self.redirect_uri = QLineEdit(
            str(config.get_in("hh.redirect_uri", "http://localhost:8989/callback"))
        )
        self.redirect_uri.setPlaceholderText("http://localhost:8989/callback")

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        form.addRow("Client ID", self.client_id)
        form.addRow("Client Secret", self.client_secret)
        form.addRow("", reveal_checkbox(self.client_secret))
        form.addRow("Redirect URI", self.redirect_uri)
        self.form.addLayout(form)
        self.add_info(
            "Redirect URI в приложении hh.ru и в этом поле должны совпадать "
            "символ в символ. Порт 8989 слушается только на время авторизации."
        )

        self.auth_button = button("Авторизоваться в hh.ru", primary=True)
        self.auth_button.clicked.connect(self._authorize)
        self.add_widget(button_row(self.auth_button))
        self.status = status_label()
        self.add_widget(self.status)
        self.add_stretch()

        self._baseline = (
            self.client_id.text().strip(),
            self.client_secret.text().strip(),
        )
        tokens_present = bool(
            wizard.secrets.get(HH_ACCESS_TOKEN) or wizard.secrets.get(HH_REFRESH_TOKEN)
        )
        self.authorized = bool(
            tokens_present and self.client_id.text().strip() and self.client_secret.text().strip()
        )
        if self.authorized:
            set_status(self.status, "Токены hh.ru уже сохранены. Можно продолжить.", "ok")
        else:
            set_status(
                self.status,
                "Введите ключи приложения и авторизуйтесь, чтобы получить токены.",
                "info",
            )

        self.client_id.textChanged.connect(self._on_fields_changed)
        self.client_secret.textChanged.connect(self._on_fields_changed)
        self.redirect_uri.textChanged.connect(self._on_fields_changed)
        self.use_api.toggled.connect(self._on_api_toggled)
        self._update_api_state()

    # ------------------------------------------------------------------ state
    def _on_fields_changed(self) -> None:
        current = (self.client_id.text().strip(), self.client_secret.text().strip())
        if self.authorized and current != self._baseline:
            self.authorized = False
            set_status(
                self.status,
                "Ключи изменены — авторизуйтесь заново, чтобы получить новые токены.",
                "warn",
            )
        self.completeChanged.emit()

    def isComplete(self) -> bool:  # noqa: N802 - Qt API
        if not self.use_api.isChecked():
            return True
        return bool(
            self.client_id.text().strip()
            and self.client_secret.text().strip()
            and self.redirect_uri.text().strip()
            and self.authorized
        )

    def _on_api_toggled(self, checked: bool) -> None:
        self._update_api_state()

    def _update_api_state(self) -> None:
        api = self.use_api.isChecked()
        for widget in (
            self.client_id,
            self.client_secret,
            self.redirect_uri,
            self.auth_button,
            self.admin_button,
        ):
            widget.setEnabled(api)
        if not api:
            set_status(
                self.status,
                "Режим веб-поиска: регистрация приложения hh.ru не требуется.",
                "ok",
            )
        elif not self.authorized:
            set_status(
                self.status,
                "Введите ключи приложения и авторизуйтесь, чтобы получить токены.",
                "info",
            )
        self.completeChanged.emit()

    # ------------------------------------------------------------------ OAuth
    def _authorize(self) -> None:
        client_id = self.client_id.text().strip()
        client_secret = self.client_secret.text().strip()
        redirect = self.redirect_uri.text().strip()
        if not client_id or not client_secret:
            QMessageBox.warning(self, "hh.ru", "Заполните Client ID и Client Secret.")
            return
        parsed = urlparse(redirect)
        if parsed.hostname not in ("localhost", "127.0.0.1") or not parsed.port:
            QMessageBox.warning(
                self,
                "Redirect URI",
                "Redirect URI должен быть вида http://localhost:8989/callback "
                "(localhost и явный порт).",
            )
            return
        server = OAuthCallbackServer(
            host="127.0.0.1",
            port=parsed.port,
            path=parsed.path or "/callback",
            timeout=180,
        )
        try:
            server.start()
        except OAuthError as exc:
            set_status(self.status, str(exc), "error")
            return

        client = self.wiz.make_hh_client()
        state = pysecrets.token_urlsafe(16)
        url = client.build_authorize_url(state, redirect)
        try:
            webbrowser.open(url)
        except Exception:
            pass
        self.auth_button.setEnabled(False)
        set_status(
            self.status,
            "Открыл браузер. Подтвердите доступ к hh.ru — жду callback до 180 секунд…",
            "info",
        )
        self.completeChanged.emit()

        def work():
            try:
                code = server.wait(expected_state=state, timeout=180)
                client.exchange_code(code, redirect)
                return client.me()
            finally:
                server.stop()

        def done(me) -> None:
            self.auth_button.setEnabled(True)
            self.wiz.store_hh_tokens(client)
            self.wiz.save_hh_settings(client_id, client_secret, redirect)
            self._baseline = (client_id, client_secret)
            self.authorized = True
            name = " ".join(
                part for part in (me.get("first_name"), me.get("last_name")) if part
            ) or str(me.get("email") or "")
            set_status(
                self.status,
                f"Авторизация успешна: {name}. Токены сохранены в keyring.",
                "ok",
            )
            self.completeChanged.emit()

        def failed(message: str) -> None:
            self.auth_button.setEnabled(True)
            set_status(self.status, f"Не удалось авторизоваться: {message}", "error")
            self.completeChanged.emit()

        run_async(self, work, done, failed)
