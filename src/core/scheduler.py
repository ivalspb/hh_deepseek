"""Windows Task Scheduler integration via ``schtasks`` (no admin rights)."""
from __future__ import annotations

import logging
import os
import subprocess
from typing import Sequence

logger = logging.getLogger(__name__)

DEFAULT_TASK_NAME = "HHAutoAgent"


class SchedulerError(Exception):
    pass


def is_supported() -> bool:
    return os.name == "nt"


def _schtasks_path() -> str:
    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    candidate = os.path.join(system_root, "System32", "schtasks.exe")
    return candidate if os.path.exists(candidate) else "schtasks"


def build_create_command(
    worker_command: str,
    interval_minutes: int,
    task_name: str = DEFAULT_TASK_NAME,
) -> list[str]:
    """Build a schtasks command that runs in the current user's context."""
    interval = max(1, int(interval_minutes))
    return [
        _schtasks_path(),
        "/Create",
        "/F",
        "/SC",
        "MINUTE",
        "/MO",
        str(interval),
        "/TN",
        task_name,
        "/TR",
        worker_command,
        "/RL",
        "LIMITED",
        "/IT",
    ]


def build_delete_command(task_name: str = DEFAULT_TASK_NAME) -> list[str]:
    return [_schtasks_path(), "/Delete", "/F", "/TN", task_name]


def build_query_command(task_name: str = DEFAULT_TASK_NAME) -> list[str]:
    return [_schtasks_path(), "/Query", "/TN", task_name]


def _run(command: Sequence[str]) -> subprocess.CompletedProcess:
    creationflags = 0
    if os.name == "nt":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        return subprocess.run(
            list(command),
            capture_output=True,
            text=True,
            timeout=40,
            creationflags=creationflags,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise SchedulerError(f"Не удалось выполнить schtasks: {exc}") from exc


def create_task(
    worker_command: str,
    interval_minutes: int,
    task_name: str = DEFAULT_TASK_NAME,
) -> None:
    if not is_supported():
        raise SchedulerError("Планировщик заданий доступен только в Windows 10/11.")
    command = build_create_command(worker_command, interval_minutes, task_name)
    result = _run(command)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise SchedulerError(
            f"Не удалось создать задачу «{task_name}» (код {result.returncode}). {detail}"
        )
    logger.info("Задача «%s» создана: каждые %s мин.", task_name, interval_minutes)


def delete_task(task_name: str = DEFAULT_TASK_NAME) -> None:
    if not is_supported():
        return
    result = _run(build_delete_command(task_name))
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        logger.warning("Не удалось удалить задачу «%s»: %s", task_name, detail)
    else:
        logger.info("Задача «%s» удалена.", task_name)


def task_exists(task_name: str = DEFAULT_TASK_NAME) -> bool:
    if not is_supported():
        return False
    result = _run(build_query_command(task_name))
    return result.returncode == 0
