from __future__ import annotations

import os

import pytest

from src.core import scheduler


def test_build_create_command():
    command = scheduler.build_create_command('"C:\\app\\HHAutoAgent.exe" --worker', 60)
    assert "/Create" in command
    assert "/SC" in command
    assert command[command.index("/MO") + 1] == "60"
    assert command[command.index("/TN") + 1] == "HHAutoAgent"
    assert command[command.index("/TR") + 1].endswith("--worker")
    assert command[command.index("/RL") + 1] == "LIMITED"
    assert "/IT" in command


def test_build_delete_and_query():
    assert "/Delete" in scheduler.build_delete_command("Task")
    assert "/Query" in scheduler.build_query_command("Task")


@pytest.mark.skipif(os.name == "nt", reason="Linux-only assertion")
def test_create_task_requires_windows():
    assert scheduler.is_supported() is False
    assert scheduler.task_exists() is False
    with pytest.raises(scheduler.SchedulerError):
        scheduler.create_task("cmd", 60)
