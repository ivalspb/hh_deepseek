"""Run blocking network calls in QThreadPool without freezing the wizard."""
from __future__ import annotations

from typing import Any, Callable

from PyQt6.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal


class _Signals(QObject):
    done = pyqtSignal(object)
    failed = pyqtSignal(str)


class _Task(QRunnable):
    def __init__(self, fn: Callable[[], Any], signals: _Signals) -> None:
        super().__init__()
        self.fn = fn
        self.signals = signals
        self.setAutoDelete(False)

    def run(self) -> None:
        try:
            result = self.fn()
        except Exception as exc:  # noqa: BLE001 - message is shown to the user
            self.signals.failed.emit(str(exc))
        else:
            self.signals.done.emit(result)


def run_async(
    owner: Any,
    fn: Callable[[], Any],
    on_done: Callable[[Any], None] | None = None,
    on_error: Callable[[str], None] | None = None,
) -> None:
    signals = _Signals()
    task = _Task(fn, signals)
    if on_done is not None:
        signals.done.connect(on_done)
    if on_error is not None:
        signals.failed.connect(on_error)

    def cleanup(*_args: Any) -> None:
        try:
            owner._active_tasks.remove(task)
        except (AttributeError, ValueError):
            pass

    signals.done.connect(cleanup)
    signals.failed.connect(cleanup)
    if not hasattr(owner, "_active_tasks"):
        owner._active_tasks = []
    owner._active_tasks.append(task)
    QThreadPool.globalInstance().start(task)
