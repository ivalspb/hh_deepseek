"""SQLite storage for seen vacancies, generated letters and approvals."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS vacancies (
    vacancy_id TEXT PRIMARY KEY,
    name TEXT NOT NULL DEFAULT '',
    employer TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    area TEXT NOT NULL DEFAULT '',
    salary TEXT NOT NULL DEFAULT '',
    relevance INTEGER,
    status TEXT NOT NULL DEFAULT 'new',
    cover_letter TEXT NOT NULL DEFAULT '',
    resume_tips TEXT NOT NULL DEFAULT '',
    tailored_resume TEXT NOT NULL DEFAULT '',
    clarifying_questions TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vacancy_id TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'pending',
    token TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    sent_at TEXT,
    approved_at TEXT,
    applied_at TEXT
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    level TEXT NOT NULL,
    message TEXT NOT NULL,
    vacancy_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_vacancies_status ON vacancies(status);
CREATE INDEX IF NOT EXISTS idx_vacancies_updated ON vacancies(updated_at);
CREATE INDEX IF NOT EXISTS idx_approvals_status ON approvals(status);
CREATE INDEX IF NOT EXISTS idx_events_vacancy ON events(vacancy_id);
"""

VACANCY_FIELDS = {
    "name",
    "employer",
    "url",
    "area",
    "salary",
    "relevance",
    "status",
    "cover_letter",
    "resume_tips",
    "tailored_resume",
    "clarifying_questions",
    "error",
}

STATUS_NEW = "new"
STATUS_QUEUED = "queued"
STATUS_APPLIED = "applied"
STATUS_DECLINED = "declined"
STATUS_FAILED = "failed"
STATUS_SKIPPED_RELEVANCE = "skipped_relevance"
STATUS_SKIPPED_STOPWORD = "skipped_stopword"


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Storage:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.init()

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.path), timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            yield conn
            conn.commit()
        finally:
            conn.close()

    def init(self) -> None:
        with self._db() as conn:
            conn.executescript(SCHEMA)
            # Migrate databases created by earlier versions.
            columns = {
                row[1] for row in conn.execute("PRAGMA table_info(vacancies)").fetchall()
            }
            if "tailored_resume" not in columns:
                conn.execute(
                    "ALTER TABLE vacancies ADD COLUMN tailored_resume TEXT NOT NULL DEFAULT ''"
                )
            if "clarifying_questions" not in columns:
                conn.execute(
                    "ALTER TABLE vacancies ADD COLUMN clarifying_questions TEXT NOT NULL DEFAULT ''"
                )

    # ------------------------------------------------------------------ vacancies
    def is_seen(self, vacancy_id: str) -> bool:
        with self._db() as conn:
            row = conn.execute(
                "SELECT 1 FROM vacancies WHERE vacancy_id = ?", (str(vacancy_id),)
            ).fetchone()
        return row is not None

    def add_vacancy(
        self,
        vacancy_id: str,
        name: str = "",
        employer: str = "",
        url: str = "",
        area: str = "",
        salary: str = "",
        status: str = STATUS_NEW,
    ) -> bool:
        now = utcnow()
        with self._db() as conn:
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO vacancies
                    (vacancy_id, name, employer, url, area, salary, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (str(vacancy_id), name, employer, url, area, salary, status, now, now),
            )
        return cursor.rowcount > 0

    def update_vacancy(self, vacancy_id: str, **fields: Any) -> None:
        updates = {key: value for key, value in fields.items() if key in VACANCY_FIELDS}
        if not updates:
            return
        updates["updated_at"] = utcnow()
        assignments = ", ".join(f"{key} = ?" for key in updates)
        values = list(updates.values()) + [str(vacancy_id)]
        with self._db() as conn:
            conn.execute(
                f"UPDATE vacancies SET {assignments} WHERE vacancy_id = ?", values
            )

    def set_status(self, vacancy_id: str, status: str, error: str | None = None) -> None:
        fields: dict[str, Any] = {"status": status}
        if error is not None:
            fields["error"] = error
        self.update_vacancy(vacancy_id, **fields)

    def get_vacancy(self, vacancy_id: str) -> dict[str, Any] | None:
        with self._db() as conn:
            row = conn.execute(
                "SELECT * FROM vacancies WHERE vacancy_id = ?", (str(vacancy_id),)
            ).fetchone()
        return dict(row) if row else None

    # ------------------------------------------------------------------ approvals
    def create_approval(self, vacancy_id: str, token: str, subject: str) -> None:
        now = utcnow()
        with self._db() as conn:
            conn.execute(
                """
                INSERT INTO approvals (vacancy_id, status, token, subject, sent_at)
                VALUES (?, 'pending', ?, ?, ?)
                ON CONFLICT(vacancy_id) DO UPDATE SET
                    status = 'pending',
                    token = excluded.token,
                    subject = excluded.subject,
                    sent_at = excluded.sent_at,
                    approved_at = NULL,
                    applied_at = NULL
                """,
                (str(vacancy_id), token, subject, now),
            )

    def pending_approvals(self) -> list[dict[str, Any]]:
        with self._db() as conn:
            rows = conn.execute(
                """
                SELECT a.*, v.name AS vacancy_name, v.employer, v.url,
                       v.cover_letter, v.relevance
                FROM approvals a
                JOIN vacancies v ON v.vacancy_id = a.vacancy_id
                WHERE a.status = 'pending'
                ORDER BY a.sent_at
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def approval_by_token(self, token: str) -> dict[str, Any] | None:
        with self._db() as conn:
            row = conn.execute(
                "SELECT * FROM approvals WHERE token = ? AND status = 'pending'",
                (token,),
            ).fetchone()
        return dict(row) if row else None

    def approval_for_vacancy(self, vacancy_id: str) -> dict[str, Any] | None:
        with self._db() as conn:
            row = conn.execute(
                "SELECT * FROM approvals WHERE vacancy_id = ?", (str(vacancy_id),)
            ).fetchone()
        return dict(row) if row else None

    def resolve_approval(self, vacancy_id: str, status: str, applied: bool = False) -> None:
        now = utcnow()
        with self._db() as conn:
            conn.execute(
                """
                UPDATE approvals
                SET status = ?,
                    approved_at = CASE WHEN ? = 'approved' THEN ? ELSE approved_at END,
                    applied_at = CASE WHEN ? THEN ? ELSE applied_at END
                WHERE vacancy_id = ?
                """,
                (status, status, now, 1 if applied else 0, now, str(vacancy_id)),
            )

    # ------------------------------------------------------------------ events & stats
    def log_event(self, level: str, message: str, vacancy_id: str | None = None) -> None:
        with self._db() as conn:
            conn.execute(
                "INSERT INTO events (ts, level, message, vacancy_id) VALUES (?, ?, ?, ?)",
                (utcnow(), level.upper(), message, vacancy_id),
            )

    def recent_vacancies(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._db() as conn:
            rows = conn.execute(
                "SELECT * FROM vacancies ORDER BY updated_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [dict(row) for row in rows]

    def recent_events(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._db() as conn:
            rows = conn.execute(
                "SELECT * FROM events ORDER BY id DESC LIMIT ?", (int(limit),)
            ).fetchall()
        return [dict(row) for row in rows]

    def stats(self) -> dict[str, int]:
        with self._db() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS amount FROM vacancies GROUP BY status"
            ).fetchall()
            pending = conn.execute(
                "SELECT COUNT(*) FROM approvals WHERE status = 'pending'"
            ).fetchone()[0]
        by_status = {row["status"]: int(row["amount"]) for row in rows}
        skipped = by_status.get(STATUS_SKIPPED_RELEVANCE, 0) + by_status.get(
            STATUS_SKIPPED_STOPWORD, 0
        )
        return {
            "total": sum(by_status.values()),
            "applied": by_status.get(STATUS_APPLIED, 0),
            "queued": by_status.get(STATUS_QUEUED, 0),
            "skipped": skipped,
            "failed": by_status.get(STATUS_FAILED, 0),
            "declined": by_status.get(STATUS_DECLINED, 0),
            "pending": int(pending),
        }
