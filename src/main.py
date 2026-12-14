"""CLI entry point: GUI by default, headless worker with --worker."""
from __future__ import annotations

import argparse
import logging
import sys

from src import __version__
from src.core.logging_setup import setup_logging


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="HH Auto Agent",
        description="Поиск вакансий на hh.ru, письма через DeepSeek и отклики.",
    )
    parser.add_argument(
        "--worker",
        action="store_true",
        help="запустить фоновый воркер один раз (используется Планировщиком)",
    )
    parser.add_argument(
        "--loop",
        action="store_true",
        help="запустить воркер в цикле с интервалом из настроек",
    )
    parser.add_argument(
        "--setup",
        action="store_true",
        help="принудительно открыть мастер настройки",
    )
    parser.add_argument(
        "--version", action="version", version=f"HH Auto Agent {__version__}"
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="уровень логирования",
    )
    return parser


def run_worker(loop: bool = False) -> int:
    from src.core.settings import load_config
    from src.worker.runner import WorkerRunner

    config = load_config()
    runner = WorkerRunner(config=config)
    try:
        if loop:
            runner.run_forever()
            return 0
        summary = runner.run_once()
        return 0 if not summary.errors else 1
    except KeyboardInterrupt:
        return 0
    except Exception as exc:  # last-resort guard for Task Scheduler runs
        logging.getLogger("HHWorker").exception("Воркер упал: %s", exc)
        return 2


def run_gui(force_setup: bool = False) -> int:
    try:
        from PyQt6.QtWidgets import QApplication, QDialog
    except ImportError as exc:
        print(
            "PyQt6 не установлен. Выполните: pip install -r requirements.txt\n"
            f"Подробности: {exc}",
            file=sys.stderr,
        )
        return 2

    from src.core.secrets import DEEPSEEK_API_KEY, HH_CLIENT_SECRET, MAIL_PASSWORD, SecretStore
    from src.core.settings import is_configured, load_config
    from src.gui.icons import app_icon
    from src.gui.main_window import MainWindow
    from src.wizard.wizard import SetupWizard

    app = QApplication(sys.argv[:1])
    app.setApplicationName("HH Auto Agent")
    app.setApplicationDisplayName("HH Auto Agent")
    app.setOrganizationName("HHAutoAgent")
    app.setWindowIcon(app_icon())
    app.setQuitOnLastWindowClosed(False)

    config = load_config()
    secrets = SecretStore()
    api_mode = str(config.get_in("search.source", "web")) == "api"
    need_setup = force_setup or not is_configured(config) or not secrets.get(DEEPSEEK_API_KEY)
    if config.get_in("mail.mode", "confirm") == "confirm" and not secrets.get(MAIL_PASSWORD):
        need_setup = True
    if api_mode and not secrets.get(HH_CLIENT_SECRET):
        need_setup = True
    if need_setup:
        wizard = SetupWizard()
        wizard.setWindowIcon(app_icon())
        if wizard.exec() != QDialog.DialogCode.Accepted:
            return 0
        config = load_config()

    window = MainWindow(config=config, secrets=secrets)
    window.show()
    return app.exec()


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv if argv is not None else sys.argv[1:])
    setup_logging(level=getattr(logging, args.log_level, logging.INFO))

    if args.worker or args.loop:
        return run_worker(loop=args.loop)
    return run_gui(force_setup=args.setup)


if __name__ == "__main__":
    sys.exit(main())
