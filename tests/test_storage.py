from __future__ import annotations

from src.core.storage import (
    STATUS_APPLIED,
    STATUS_QUEUED,
    STATUS_SKIPPED_RELEVANCE,
    Storage,
)


def test_vacancy_lifecycle(tmp_path):
    storage = Storage(tmp_path / "history.db")
    assert not storage.is_seen("v1")
    assert storage.add_vacancy(
        "v1", name="Python dev", employer="ACME", url="https://hh.ru/vacancy/1"
    )
    assert storage.is_seen("v1")
    assert not storage.add_vacancy("v1", name="duplicate")

    storage.update_vacancy(
        "v1", relevance=8, cover_letter="Hello", resume_tips="Add FastAPI"
    )
    storage.set_status("v1", STATUS_APPLIED)
    row = storage.get_vacancy("v1")
    assert row["relevance"] == 8
    assert row["cover_letter"] == "Hello"
    assert row["status"] == STATUS_APPLIED

    stats = storage.stats()
    assert stats["total"] == 1
    assert stats["applied"] == 1


def test_approval_flow(tmp_path):
    storage = Storage(tmp_path / "history.db")
    storage.add_vacancy("v2", name="Backend", employer="X")
    storage.set_status("v2", STATUS_QUEUED)
    storage.create_approval("v2", "token123", "[HH-APPROVE #token123] Backend")

    pending = storage.pending_approvals()
    assert len(pending) == 1
    assert pending[0]["vacancy_name"] == "Backend"
    assert storage.approval_by_token("token123") is not None
    assert storage.approval_by_token("wrong") is None

    storage.resolve_approval("v2", "sent", applied=True)
    assert storage.pending_approvals() == []
    row = storage.approval_for_vacancy("v2")
    assert row["status"] == "sent"
    assert row["applied_at"]


def test_stats_counts_skipped_and_events(tmp_path):
    storage = Storage(tmp_path / "history.db")
    storage.add_vacancy("a", status=STATUS_SKIPPED_RELEVANCE)
    storage.add_vacancy("b", status=STATUS_APPLIED)
    storage.log_event("INFO", "test event", "a")
    stats = storage.stats()
    assert stats["total"] == 2
    assert stats["skipped"] == 1
    assert stats["applied"] == 1
    events = storage.recent_events()
    assert events[0]["message"] == "test event"
    assert len(storage.recent_vacancies()) == 2
