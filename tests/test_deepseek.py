from __future__ import annotations

import pytest

from src.core.deepseek_client import (
    DeepSeekError,
    Evaluation,
    build_messages,
    parse_evaluation,
)


def test_parse_plain_json():
    evaluation = parse_evaluation(
        '{"relevance": 8, "cover_letter": "Здравствуйте!", "resume_tips": "Add SQL"}'
    )
    assert evaluation == Evaluation(
        relevance=8,
        cover_letter="Здравствуйте!",
        resume_tips="Add SQL",
        raw=evaluation.raw,
    )


def test_parse_fenced_json_and_clamp():
    evaluation = parse_evaluation(
        "```json\n{\"relevance\": 15, \"cover_letter\": \"Text\"}\n```"
    )
    assert evaluation.relevance == 10
    assert evaluation.cover_letter == "Text"
    assert parse_evaluation(
        '{"relevance": "8/10", "cover_letter": "Text"}'
    ).relevance == 8


def test_parse_invalid():
    with pytest.raises(DeepSeekError):
        parse_evaluation("not json")
    with pytest.raises(DeepSeekError):
        parse_evaluation('{"relevance": 5, "cover_letter": ""}')


def test_build_messages_contains_context():
    messages = build_messages(
        {"name": "Python Developer", "description": "<p>FastAPI</p>"},
        "5 лет Python",
        "Python backend",
    )
    assert messages[0]["role"] == "system"
    assert "Python Developer" in messages[1]["content"]
    assert "FastAPI" in messages[1]["content"]
    assert "5 лет Python" in messages[1]["content"]
    assert "JSON" in messages[1]["content"]


def test_parse_tailored_resume_and_questions():
    evaluation = parse_evaluation(
        '{"relevance": 7, "cover_letter": "Hi", '
        '"tailored_resume": "Опыт: Python", "clarifying_questions": "Какие цифры?"}'
    )
    assert evaluation.tailored_resume == "Опыт: Python"
    assert evaluation.clarifying_questions == "Какие цифры?"


def test_parse_without_new_fields_defaults_empty():
    evaluation = parse_evaluation('{"relevance": 5, "cover_letter": "Hi"}')
    assert evaluation.tailored_resume == ""
    assert evaluation.clarifying_questions == ""


def test_build_messages_custom_system_prompt():
    messages = build_messages(
        {"name": "Backend", "description": "FastAPI"},
        "Python",
        system_prompt="CUSTOM SYSTEM PROMPT",
    )
    assert messages[0]["role"] == "system"
    assert messages[0]["content"] == "CUSTOM SYSTEM PROMPT"
