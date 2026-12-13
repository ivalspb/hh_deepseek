"""Filesystem locations used by the application (Windows %APPDATA% aware)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIR_NAME = "HHAutoAgent"


def app_data_dir() -> Path:
    """Return per-user data directory and create it if needed."""
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    path = base / APP_DIR_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_path() -> Path:
    return app_data_dir() / "config.json"


def db_path() -> Path:
    return app_data_dir() / "history.db"


def log_path() -> Path:
    return app_data_dir() / "worker.log"


def secrets_fallback_path() -> Path:
    return app_data_dir() / "secrets.json"


def project_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def assets_dir() -> Path:
    if getattr(sys, "frozen", False):
        bundle = Path(getattr(sys, "_MEIPASS", project_root()))
        return bundle / "assets"
    return project_root() / "assets"


def guides_dir() -> Path:
    return assets_dir() / "guides"


def worker_command() -> str:
    """Command line registered in Windows Task Scheduler."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --worker'
    entry = project_root() / "hh_auto_agent.py"
    return f'"{sys.executable}" "{entry}" --worker'
