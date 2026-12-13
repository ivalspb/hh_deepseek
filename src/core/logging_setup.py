"""Rotating file logging for GUI and headless worker."""
from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from src.core import paths

LOG_FORMAT = "%(asctime)s %(levelname)-8s [%(name)s] %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def setup_logging(
    log_file: Path | None = None,
    level: int = logging.INFO,
    console: bool = True,
    max_bytes: int = 1_000_000,
    backup_count: int = 5,
) -> Path:
    """Configure root logging once and return the log file path."""
    target = Path(log_file) if log_file else paths.log_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        if sys.stderr is not None:
            print(f"Cannot create log directory {target.parent}: {exc}", file=sys.stderr)

    root = logging.getLogger()
    already = any(
        isinstance(handler, RotatingFileHandler)
        and Path(getattr(handler, "baseFilename", "")) == target.resolve()
        for handler in root.handlers
    )
    if not already:
        try:
            file_handler = RotatingFileHandler(
                target,
                maxBytes=max_bytes,
                backupCount=backup_count,
                encoding="utf-8",
            )
        except OSError as exc:
            if sys.stderr is not None:
                print(f"Cannot open log file {target}: {exc}", file=sys.stderr)
        else:
            file_handler.setFormatter(logging.Formatter(LOG_FORMAT, DATE_FORMAT))
            root.addHandler(file_handler)

    if console and sys.stderr is not None:
        if not any(
            isinstance(handler, logging.StreamHandler)
            and not isinstance(handler, RotatingFileHandler)
            and getattr(handler, "stream", None) is sys.stderr
            for handler in root.handlers
        ):
            stream = logging.StreamHandler(sys.stderr)
            stream.setFormatter(logging.Formatter(LOG_FORMAT, DATE_FORMAT))
            root.addHandler(stream)

    root.setLevel(level)
    # httpx logs full request URLs at INFO; keep the worker log readable.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("openai").setLevel(logging.WARNING)
    logging.getLogger("keyring").setLevel(logging.WARNING)
    return target
