"""Secret storage backed by the OS credential manager (``keyring``).

On Windows this is the Credential Manager. On Linux/macOS a proper keyring
backend is used when available. If no backend exists (e.g. headless dev
machine) the class falls back to a JSON file with mode 0600 and writes a
warning to the log — set ``HHAUTOAGENT_NO_FILE_SECRETS=1`` to disable that.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from src.core import paths

logger = logging.getLogger(__name__)

SERVICE_NAME = "HHAutoAgent"

HH_CLIENT_SECRET = "hh_client_secret"
HH_ACCESS_TOKEN = "hh_access_token"
HH_REFRESH_TOKEN = "hh_refresh_token"
DEEPSEEK_API_KEY = "deepseek_api_key"
MAIL_PASSWORD = "mail_password"
SUPERJOB_APP_ID = "superjob_app_id"

ALL_KEYS = (
    HH_CLIENT_SECRET,
    HH_ACCESS_TOKEN,
    HH_REFRESH_TOKEN,
    DEEPSEEK_API_KEY,
    MAIL_PASSWORD,
    SUPERJOB_APP_ID,
)


class SecretStore:
    def __init__(
        self,
        service: str = SERVICE_NAME,
        fallback_path: Path | None = None,
        allow_file_fallback: bool | None = None,
    ) -> None:
        self.service = service
        self.fallback_path = Path(fallback_path) if fallback_path else paths.secrets_fallback_path()
        if allow_file_fallback is None:
            allow_file_fallback = os.environ.get("HHAUTOAGENT_NO_FILE_SECRETS") != "1"
        self.allow_file_fallback = allow_file_fallback
        self._keyring_failed = False

    # ------------------------------------------------------------------ keyring
    def _keyring(self) -> Any:
        try:
            import keyring  # local import: keeps module importable without it
        except ImportError:
            return None
        if os.name == "nt" and not getattr(self, "_windows_backend_configured", False):
            # Bundled PyInstaller apps may not expose keyring entry points; pin
            # the native Windows backend explicitly.
            self._windows_backend_configured = True
            try:
                from keyring.backends.Windows import WinVaultKeyring

                keyring.set_keyring(WinVaultKeyring())
            except Exception:
                pass
        return keyring

    def _disable_keyring(self, exc: Exception) -> None:
        if not self._keyring_failed:
            self._keyring_failed = True
            logger.warning(
                "Системное хранилище секретов недоступно (%s). "
                "Использую локальный файл %s с правами 0600.",
                exc,
                self.fallback_path,
            )

    # ------------------------------------------------------------------ public
    def get(self, key: str) -> str | None:
        keyring = self._keyring()
        if keyring is not None and not self._keyring_failed:
            try:
                value = keyring.get_password(self.service, key)
                if value:
                    return value
            except Exception as exc:  # NoKeyringError, DBus errors, etc.
                self._disable_keyring(exc)
        return self._read_fallback().get(key)

    def set(self, key: str, value: str | None) -> None:
        if value is None or value == "":
            self.delete(key)
            return
        keyring = self._keyring()
        if keyring is not None and not self._keyring_failed:
            try:
                keyring.set_password(self.service, key, value)
                self._write_fallback({k: v for k, v in self._read_fallback().items() if k != key})
                return
            except Exception as exc:
                self._disable_keyring(exc)
        if not self.allow_file_fallback:
            raise RuntimeError(
                "Не удалось сохранить секрет: системное хранилище недоступно, "
                "а файловый fallback отключён (HHAUTOAGENT_NO_FILE_SECRETS=1)."
            )
        data = self._read_fallback()
        data[key] = value
        self._write_fallback(data)

    def delete(self, key: str) -> None:
        keyring = self._keyring()
        if keyring is not None and not self._keyring_failed:
            try:
                keyring.delete_password(self.service, key)
            except Exception:
                pass
        data = self._read_fallback()
        if key in data:
            data.pop(key, None)
            self._write_fallback(data)

    def has(self, key: str) -> bool:
        return bool(self.get(key))

    # ------------------------------------------------------------------ file fallback
    def _read_fallback(self) -> dict[str, str]:
        try:
            if self.fallback_path.exists():
                with self.fallback_path.open("r", encoding="utf-8") as fh:
                    data = json.load(fh)
                if isinstance(data, dict):
                    return {str(k): str(v) for k, v in data.items()}
        except (OSError, ValueError) as exc:
            logger.warning("Не удалось прочитать файл секретов %s: %s", self.fallback_path, exc)
        return {}

    def _write_fallback(self, data: dict[str, str]) -> None:
        if not data:
            try:
                self.fallback_path.unlink(missing_ok=True)
            except OSError:
                pass
            return
        if not self.allow_file_fallback:
            return
        self.fallback_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.fallback_path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            os.chmod(self.fallback_path, 0o600)
        except OSError as exc:
            logger.error("Не удалось записать файл секретов %s: %s", self.fallback_path, exc)
