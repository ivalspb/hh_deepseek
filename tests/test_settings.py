from __future__ import annotations

import json

from src.core.settings import (
    Config,
    is_configured,
    load_config,
    parse_list,
    save_config,
    validate_config,
)


def test_defaults_and_nested_access(tmp_path):
    config = load_config(tmp_path / "missing.json")
    assert config.get_in("deepseek.model") == "deepseek-chat"
    assert config.get_in("mail.mode") == "confirm"
    assert config.get_in("nope.key", "fallback") == "fallback"
    config.set_in("hh.resume_id", "123")
    assert config.get_in("hh.resume_id") == "123"
    assert isinstance(config, Config)


def test_save_and_load_roundtrip(tmp_path):
    path = tmp_path / "config.json"
    config = load_config(path)
    config.set_in("deepseek.model", "deepseek-reasoner")
    config.set_in("search.area", ["1", "2"])
    save_config(config, path)
    loaded = load_config(path)
    assert loaded.get_in("deepseek.model") == "deepseek-reasoner"
    assert loaded.get_in("search.area") == ["1", "2"]


def test_corrupted_json_falls_back_to_defaults(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{not json", encoding="utf-8")
    config = load_config(path)
    assert config.get_in("deepseek.base_url") == "https://api.deepseek.com"


def test_parse_list():
    assert parse_list("Python, SQL; python\nFastAPI") == ["Python", "SQL", "FastAPI"]
    assert parse_list(None) == []
    assert parse_list(["a", " a ", "b"]) == ["a", "b"]


def test_validate_config_confirm_requires_email(tmp_path):
    config = load_config(tmp_path / "missing.json")
    config.set_in("hh.client_id", "cid")
    config.set_in("hh.resume_id", "rid")
    config.set_in("mail.mode", "confirm")
    config.set_in("mail.email", "")
    errors = validate_config(config)
    assert any("Email" in error for error in errors)

    config.set_in("mail.email", "user@example.ru")
    assert validate_config(config) == []


def test_is_configured(tmp_path):
    config = load_config(tmp_path / "missing.json")
    assert not is_configured(config)
    config.set_in("hh.client_id", "cid")
    config.set_in("mail.email", "user@example.ru")
    config.set_in("hh.resume_id", "rid")
    assert is_configured(config)
    assert json.dumps(config)  # serialisable


def test_validate_web_mode_does_not_require_client_id(tmp_path):
    config = load_config(tmp_path / "missing.json")
    config.set_in("search.source", "web")
    config.set_in("mail.email", "user@example.ru")
    config.set_in("resume.base_text", "Python, FastAPI")
    assert validate_config(config) == []


def test_validate_api_mode_requires_client_id(tmp_path):
    config = load_config(tmp_path / "missing.json")
    config.set_in("search.source", "api")
    config.set_in("mail.email", "user@example.ru")
    config.set_in("hh.resume_id", "rid")
    errors = validate_config(config)
    assert any("Client ID" in error for error in errors)


def test_is_configured_web_without_client_id(tmp_path):
    config = load_config(tmp_path / "missing.json")
    config.set_in("search.source", "web")
    config.set_in("mail.email", "user@example.ru")
    config.set_in("resume.base_text", "Python")
    assert is_configured(config)
