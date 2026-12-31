from __future__ import annotations

import json
import sys
import types
from dataclasses import replace

from agent.baladiya.llm import GroqProposalInterpreter


def test_mock_mode_without_key_is_labelled(settings):
    interpreter = GroqProposalInterpreter(replace(settings, llm_mode="auto", groq_api_key=""))
    result = interpreter.interpret("Réparation de la route devant l'école.")
    assert result["is_mock"] is True
    assert result["provider"] == "mock"
    assert "GROQ_API_KEY" in result["fallback_reason"]


def test_explicit_mock_mode(settings):
    interpreter = GroqProposalInterpreter(replace(settings, llm_mode="mock", groq_api_key="key"))
    result = interpreter.interpret("Installation de lampadaires.")
    assert result["is_mock"] is True
    assert "intentional mock" in result["fallback_reason"]


class _Message:
    def __init__(self, content: str) -> None:
        self.content = content


class _Choice:
    def __init__(self, content: str) -> None:
        self.message = _Message(content)


class _Completions:
    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def create(self, **kwargs):
        return types.SimpleNamespace(choices=[_Choice(json.dumps(self.payload))])


class _FakeGroq:
    payload: dict = {}

    def __init__(self, **kwargs) -> None:
        self.chat = types.SimpleNamespace(completions=_Completions(self.payload))


def test_real_groq_success_is_marked_not_mock(settings, monkeypatch):
    import groq

    _FakeGroq.payload = {
        "language": "fr",
        "category": "voirie",
        "summary_fr": "Réparation de la chaussée devant une école.",
        "location_hint": "Kasserine",
        "is_actionable": True,
        "missing_fields": [],
        "confidence": 0.91,
    }
    monkeypatch.setattr(groq, "Groq", _FakeGroq)
    interpreter = GroqProposalInterpreter(
        replace(
            settings,
            llm_mode="auto",
            groq_api_key="test-key",
            groq_max_retries=0,
        )
    )
    result = interpreter.interpret("Réparation de la route devant l'école.")
    assert result["is_mock"] is False
    assert result["provider"] == "groq"
    assert result["confidence"] == 0.91


class _BrokenGroq:
    def __init__(self, **kwargs) -> None:
        raise RuntimeError("provider down")


def test_groq_error_falls_back_to_labelled_mock(settings, monkeypatch):
    import groq

    monkeypatch.setattr(groq, "Groq", _BrokenGroq)
    interpreter = GroqProposalInterpreter(
        replace(settings, llm_mode="auto", groq_api_key="test-key", groq_max_retries=1)
    )
    result = interpreter.interpret("Réparation de la route.")
    assert result["is_mock"] is True
    assert "provider down" in result["fallback_reason"]


def test_invalid_groq_financial_summary_is_rejected(settings, monkeypatch):
    import groq

    class _BadPayloadGroq(_FakeGroq):
        payload = {
            "language": "fr",
            "category": "voirie",
            "summary_fr": "Le coût exact est 500 TND.",
            "location_hint": "",
            "is_actionable": True,
            "missing_fields": [],
            "confidence": 0.8,
        }

    monkeypatch.setattr(groq, "Groq", _BadPayloadGroq)
    interpreter = GroqProposalInterpreter(
        replace(settings, llm_mode="auto", groq_api_key="test-key", groq_max_retries=0)
    )
    result = interpreter.interpret("Réparation de la route.")
    assert result["is_mock"] is True
    assert "validation" in result["fallback_reason"].lower() or "tnd" in result[
        "fallback_reason"
    ].lower()
