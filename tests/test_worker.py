from __future__ import annotations

from src.core.deepseek_client import Evaluation
from src.core.hh_client import HHApiError
from src.core.mail_client import ApprovalReply
from src.core.secrets import (
    DEEPSEEK_API_KEY,
    HH_ACCESS_TOKEN,
    HH_CLIENT_SECRET,
    HH_REFRESH_TOKEN,
    MAIL_PASSWORD,
    SUPERJOB_APP_ID,
)
from src.core.settings import load_config
from src.core.storage import Storage
from src.worker.runner import WorkerRunner

VACANCY = {
    "id": "1",
    "name": "Python Developer",
    "employer": {"name": "ACME"},
    "area": {"name": "Москва"},
    "alternate_url": "https://hh.ru/vacancy/1",
}
DETAILS = {**VACANCY, "description": "<p>FastAPI, PostgreSQL, remote</p>"}


class FakeSecrets:
    def __init__(self, values=None):
        self.values = {
            HH_CLIENT_SECRET: "client-secret",
            HH_ACCESS_TOKEN: "access",
            HH_REFRESH_TOKEN: "refresh",
            DEEPSEEK_API_KEY: "sk-test",
            MAIL_PASSWORD: "mail-pass",
        }
        if values:
            self.values.update(values)

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value):
        self.values[key] = value


class FakeHH:
    def __init__(self, items=None, apply_error=None):
        self.items = [dict(VACANCY)] if items is None else items
        self.applied = []
        self.params = []
        self.apply_error = apply_error

    def search_vacancies(self, params):
        self.params.append(params)
        return {"items": self.items}

    def get_vacancy(self, vacancy_id):
        return dict(DETAILS)

    def apply(self, vacancy_id, resume_id, message):
        if self.apply_error:
            raise self.apply_error
        self.applied.append((vacancy_id, resume_id, message))


class FakeDeepSeek:
    def __init__(self, relevance=8):
        self.relevance = relevance
        self.calls = []

    def evaluate_vacancy(
        self, vacancy, resume_text="", resume_title="", extra_instructions="", system_prompt=None
    ):
        self.calls.append(vacancy["name"])
        return Evaluation(
            relevance=self.relevance,
            cover_letter=f"Cover for {vacancy['name']}",
            resume_tips="Add FastAPI",
            tailored_resume=f"Tailored for {vacancy['name']}",
            clarifying_questions="Q1",
        )


class FakeMail:
    def __init__(self):
        self.sent = []
        self.replies = []
        self.links = []

    def send(self, subject, body, to=None, headers=None, attachments=None):
        self.sent.append(
            {
                "subject": subject,
                "body": body,
                "headers": headers or {},
                "attachments": attachments or [],
            }
        )

    def fetch_approval_replies(self):
        return list(self.replies)

    def fetch_vacancy_links(self):
        return list(self.links)


def make_config(tmp_path, mode="auto"):
    config = load_config(tmp_path / "config.json")
    config.set_in("hh.client_id", "cid")
    config.set_in("hh.resume_id", "rid")
    config.set_in("hh.resume_title", "Python backend")
    config.set_in("deepseek.relevance_threshold", 6)
    config.set_in("mail.mode", mode)
    config.set_in("mail.email", "user@mail.ru")
    config.set_in("search.pages", 1)
    config.set_in("search.per_page", 20)
    config.set_in("search.max_per_run", 10)
    config.set_in("runtime.auto_delay_min", 0)
    config.set_in("runtime.auto_delay_max", 0)
    config.set_in("resume.base_text", "5 лет Python, FastAPI")
    config.set_in("search.source", "api")
    return config


def test_auto_mode_applies_and_skips_seen(tmp_path):
    storage = Storage(tmp_path / "history.db")
    hh = FakeHH()
    deepseek = FakeDeepSeek(8)
    sleeps = []
    runner = WorkerRunner(
        make_config(tmp_path, "auto"),
        storage=storage,
        secrets=FakeSecrets(),
        hh=hh,
        deepseek=deepseek,
        mail=FakeMail(),
        sleep=sleeps.append,
    )
    summary = runner.run_once()
    assert summary.errors == []
    assert summary.applied == 1
    assert summary.searched == 1
    assert hh.applied == [("1", "rid", "Cover for Python Developer")]
    assert sleeps == []  # no pause before the first application
    assert hh.params[0]["page"] == 0  # hh.ru pagination starts from page 0

    row = storage.get_vacancy("1")
    assert row["status"] == "applied"
    assert row["relevance"] == 8
    assert row["cover_letter"].startswith("Cover")

    second_hh = FakeHH()
    second_deepseek = FakeDeepSeek(8)
    second = WorkerRunner(
        make_config(tmp_path, "auto"),
        storage=storage,
        secrets=FakeSecrets(),
        hh=second_hh,
        deepseek=second_deepseek,
        mail=FakeMail(),
        sleep=sleeps.append,
    ).run_once()
    assert second.applied == 0
    assert second_hh.applied == []
    assert second_deepseek.calls == []


def test_low_relevance_is_skipped(tmp_path):
    storage = Storage(tmp_path / "history.db")
    hh = FakeHH()
    summary = WorkerRunner(
        make_config(tmp_path, "auto"),
        storage=storage,
        secrets=FakeSecrets(),
        hh=hh,
        deepseek=FakeDeepSeek(3),
        mail=FakeMail(),
    ).run_once()
    assert summary.skipped == 1
    assert summary.applied == 0
    assert hh.applied == []
    assert storage.get_vacancy("1")["status"] == "skipped_relevance"


def test_confirm_mode_then_email_approval(tmp_path):
    storage = Storage(tmp_path / "history.db")
    mail = FakeMail()
    hh = FakeHH()
    config = make_config(tmp_path, "confirm")
    summary = WorkerRunner(
        config,
        storage=storage,
        secrets=FakeSecrets(),
        hh=hh,
        deepseek=FakeDeepSeek(9),
        mail=mail,
        documents_dir=tmp_path / "docs",
    ).run_once()
    assert summary.queued == 1
    assert len(mail.sent) == 1
    assert mail.sent[0]["subject"].startswith("[HH-APPROVE #")
    assert mail.sent[0]["headers"]["X-HH-Auto-Agent"] == "approval"
    assert "Cover for Python Developer" in mail.sent[0]["body"]
    assert hh.applied == []
    assert [a[0] for a in mail.sent[0]["attachments"]] == ["resume.docx", "cover_letter.docx"]
    assert storage.get_vacancy("1")["tailored_resume"].startswith("Tailored")
    assert storage.get_vacancy("1")["clarifying_questions"] == "Q1"
    assert "Q1" in mail.sent[0]["body"]
    assert "Во вложении" in mail.sent[0]["body"]

    pending = storage.pending_approvals()
    assert len(pending) == 1
    token = pending[0]["token"]
    mail.replies = [ApprovalReply(token=token, approved=True, text="Да")]

    hh2 = FakeHH(items=[])
    summary2 = WorkerRunner(
        config,
        storage=storage,
        secrets=FakeSecrets(),
        hh=hh2,
        deepseek=FakeDeepSeek(9),
        mail=mail,
        documents_dir=tmp_path / "docs",
    ).run_once()
    assert summary2.applied == 1
    assert hh2.applied == [("1", "rid", "Cover for Python Developer")]
    assert storage.get_vacancy("1")["status"] == "applied"
    assert storage.approval_for_vacancy("1")["status"] == "sent"


def test_email_decline_skips_vacancy(tmp_path):
    storage = Storage(tmp_path / "history.db")
    mail = FakeMail()
    config = make_config(tmp_path, "confirm")
    WorkerRunner(
        config,
        storage=storage,
        secrets=FakeSecrets(),
        hh=FakeHH(),
        deepseek=FakeDeepSeek(9),
        mail=mail,
        documents_dir=tmp_path / "docs",
    ).run_once()
    token = storage.pending_approvals()[0]["token"]
    mail.replies = [ApprovalReply(token=token, approved=False, text="Нет")]

    hh2 = FakeHH(items=[])
    summary = WorkerRunner(
        config,
        storage=storage,
        secrets=FakeSecrets(),
        hh=hh2,
        deepseek=FakeDeepSeek(9),
        mail=mail,
        documents_dir=tmp_path / "docs",
    ).run_once()
    assert summary.declined == 1
    assert hh2.applied == []
    assert storage.get_vacancy("1")["status"] == "declined"
    assert storage.approval_for_vacancy("1")["status"] == "declined"


def test_apply_error_is_recorded(tmp_path):
    storage = Storage(tmp_path / "history.db")
    summary = WorkerRunner(
        make_config(tmp_path, "auto"),
        storage=storage,
        secrets=FakeSecrets(),
        hh=FakeHH(apply_error=HHApiError(400, "vacancy archived")),
        deepseek=FakeDeepSeek(8),
        mail=FakeMail(),
    ).run_once()
    assert summary.failed == 1
    assert summary.errors
    assert storage.get_vacancy("1")["status"] == "failed"


def test_analyze_imported_url(tmp_path, monkeypatch):
    from src.core import vacancy_import

    monkeypatch.setattr(
        vacancy_import,
        "fetch_vacancy_from_url",
        lambda url, **kwargs: {
            "vacancy_id": "777",
            "name": "Data Engineer",
            "employer": "ACME",
            "area": "СПб",
            "salary": "200000",
            "description": "Python, SQL",
            "url": "https://hh.ru/vacancy/777",
            "source": "hh.ru",
        },
    )
    storage = Storage(tmp_path / "history.db")
    mail = FakeMail()
    runner = WorkerRunner(
        make_config(tmp_path, "confirm"),
        storage=storage,
        secrets=FakeSecrets(),
        hh=FakeHH(items=[]),
        deepseek=FakeDeepSeek(9),
        mail=mail,
        documents_dir=tmp_path / "docs",
    )
    result = runner.analyze_imported("https://hh.ru/vacancy/777")
    assert result["relevance"] == 9
    assert storage.get_vacancy("777")["tailored_resume"].startswith("Tailored")
    assert len(mail.sent) == 1
    assert [a[0] for a in mail.sent[0]["attachments"]] == ["resume.docx", "cover_letter.docx"]


def test_email_shared_link_is_imported(tmp_path, monkeypatch):
    from src.core import vacancy_import

    monkeypatch.setattr(
        vacancy_import,
        "fetch_vacancy_from_url",
        lambda url, **kwargs: {
            "vacancy_id": "555",
            "name": "Shared Job",
            "employer": "ACME",
            "area": "СПб",
            "salary": "",
            "description": "Python, SQL",
            "url": url,
            "source": "hh.ru",
        },
    )
    storage = Storage(tmp_path / "history.db")
    mail = FakeMail()
    mail.links = [{"url": "https://hh.ru/vacancy/555", "subject": "share", "sender": "me"}]
    summary = WorkerRunner(
        make_config(tmp_path, "confirm"),
        storage=storage,
        secrets=FakeSecrets(),
        hh=FakeHH(items=[]),
        deepseek=FakeDeepSeek(9),
        mail=mail,
        documents_dir=tmp_path / "docs",
    ).run_once()
    assert summary.imported == 1
    assert storage.get_vacancy("555")["tailored_resume"].startswith("Tailored")
    assert mail.sent == []  # auto-import does not send a new e-mail


def test_superjob_source_queues_email(tmp_path, monkeypatch):
    from src.core import superjob_client

    class FakeSuperJob:
        def __init__(self, app_id, **kwargs):
            pass

        def search_vacancies(self, keyword, *, count=20, page=0, town=None):
            if page > 0:
                return []
            return [
                {
                    "id": 7,
                    "profession": "Backend",
                    "firm_name": "ACME",
                    "town": {"title": "СПб"},
                    "payment_from": 100000,
                    "payment_to": 150000,
                    "currency": "RUR",
                    "link": "https://www.superjob.ru/vakansii/7.html",
                }
            ]

        def get_vacancy(self, vacancy_id):
            return {"work": "FastAPI"}

        def close(self):
            pass

    monkeypatch.setattr(superjob_client, "SuperJobClient", FakeSuperJob)
    config = make_config(tmp_path, "confirm")
    config.set_in("superjob.enabled", True)
    storage = Storage(tmp_path / "history.db")
    mail = FakeMail()
    summary = WorkerRunner(
        config,
        storage=storage,
        secrets=FakeSecrets({SUPERJOB_APP_ID: "appid"}),
        hh=FakeHH(items=[]),
        deepseek=FakeDeepSeek(9),
        mail=mail,
        documents_dir=tmp_path / "docs",
    ).run_once()
    assert summary.queued == 1
    assert storage.get_vacancy("sj:7") is not None
    assert mail.sent and mail.sent[0]["subject"].startswith("[HH-APPROVE #")


def test_web_search_passes_metro(tmp_path, monkeypatch):
    from src.core import vacancy_import

    captured = {}
    monkeypatch.setattr(vacancy_import, "resolve_area_id", lambda value: "2")
    monkeypatch.setattr(
        vacancy_import,
        "resolve_metro_ids",
        lambda area, sels: ["16.236"] if area == "2" else [],
    )

    def fake_search(**kwargs):
        captured.update(kwargs)
        return []

    monkeypatch.setattr(vacancy_import, "search_hh_web", fake_search)
    config = make_config(tmp_path, "confirm")
    config.set_in("search.source", "web")
    config.set_in("search.area", ["Санкт-Петербург"])
    config.set_in("search.metro", ["Рыбацкое"])
    WorkerRunner(
        config,
        storage=Storage(tmp_path / "history.db"),
        secrets=FakeSecrets(),
        hh=FakeHH(items=[]),
        deepseek=FakeDeepSeek(9),
        mail=FakeMail(),
        documents_dir=tmp_path / "docs",
    ).run_once()
    assert captured.get("metro") == ["16.236"]


def test_web_search_imports_and_queues(tmp_path, monkeypatch):
    from src.core import vacancy_import

    monkeypatch.setattr(
        vacancy_import, "search_hh_web", lambda **kwargs: ["https://hh.ru/vacancy/888"]
    )
    monkeypatch.setattr(
        vacancy_import,
        "fetch_vacancy_from_url",
        lambda url, **kwargs: {
            "vacancy_id": "888",
            "name": "Web Job",
            "employer": "ACME",
            "area": "СПб",
            "salary": "",
            "description": "Python",
            "url": url,
            "source": "hh.ru",
        },
    )
    config = make_config(tmp_path, "confirm")
    config.set_in("search.source", "web")
    storage = Storage(tmp_path / "history.db")
    mail = FakeMail()
    summary = WorkerRunner(
        config,
        storage=storage,
        secrets=FakeSecrets(),
        hh=FakeHH(items=[]),
        deepseek=FakeDeepSeek(9),
        mail=mail,
        documents_dir=tmp_path / "docs",
    ).run_once()
    assert summary.queued == 1
    assert storage.get_vacancy("888") is not None
    assert mail.sent and mail.sent[0]["subject"].startswith("[HH-APPROVE #")


def test_web_mode_validates_without_hh_secret(tmp_path, monkeypatch):
    from src.core import vacancy_import

    monkeypatch.setattr(vacancy_import, "search_hh_web", lambda **kwargs: [])
    config = make_config(tmp_path, "confirm")
    config.set_in("search.source", "web")
    config.set_in("hh.resume_id", "")
    secrets = FakeSecrets()
    for key in (HH_CLIENT_SECRET, HH_ACCESS_TOKEN, HH_REFRESH_TOKEN):
        secrets.values.pop(key, None)
    summary = WorkerRunner(
        config,
        storage=Storage(tmp_path / "history.db"),
        secrets=secrets,
        hh=FakeHH(items=[]),
        deepseek=FakeDeepSeek(9),
        mail=FakeMail(),
        documents_dir=tmp_path / "docs",
    ).run_once()
    assert not any("Client Secret" in message for message in summary.errors)
    assert not any("resume-ID" in message for message in summary.errors)
