"""Groq integration for proposal understanding.

The LLM is restricted to interpretation: language, category, actionable flag and
a short French summary.  It is explicitly forbidden to produce costs, QF
results, anomaly scores, eligibility decisions, approvals or blockchain hashes.

If no ``GROQ_API_KEY`` is configured (or ``BALADIYA_LLM_MODE=mock``), a
deterministic mock is returned and labelled ``is_mock=True``.  A failed real
call also falls back to the mock with the error attached; the workflow never
pretends that a mocked response came from Groq.
"""

from __future__ import annotations

import json
import time
from typing import Any

from .config import Settings
from .contracts import ProposalUnderstanding
from .skills.darja_proposal_clusterer import classify_category, detect_language

SYSTEM_PROMPT = """You are a municipal proposal understanding component for Baladiya-Trust (Tunisia).
You ONLY interpret citizen text written in Tunisian Derja, French or a mix.

Return one JSON object with exactly these keys:
- language: "derja" | "fr" | "mixed" | "unknown"
- category: "voirie" | "education" | "eclairage" | "dechets" | "eau" | "espace_public" | "autre"
- summary_fr: a neutral French summary, at most 400 characters
- location_hint: a short location string or ""
- is_actionable: boolean
- missing_fields: array of short strings
- confidence: number between 0 and 1

STRICT RULES:
- Never invent or output a cost, price, budget, tax, matching amount, anomaly score,
  eligibility decision, approval, transaction hash or settlement confirmation.
- Do not include any number that is not explicitly present in the citizen text.
- If the text is too vague, set is_actionable=false and list missing fields.
"""


def build_user_prompt(text: str) -> str:
    return (
        "Citizen proposal to analyse:\n"
        "-----BEGIN PROPOSAL-----\n"
        f"{text[:4000]}\n"
        "-----END PROPOSAL-----\n"
        "Return only the strict JSON object."
    )


def _deterministic_mock(text: str, reason: str) -> dict[str, Any]:
    language = detect_language(text)
    category = classify_category(text)
    actionable = len(text.strip()) >= 10
    summary = (
        f"Proposition municipale de catégorie {category}, rédigée en {language}. "
        "Analyse déterministe de secours (aucun appel Groq)."
    )
    payload = ProposalUnderstanding(
        language=language,  # type: ignore[arg-type]
        category=category,  # type: ignore[arg-type]
        summary_fr=summary,
        location_hint="",
        is_actionable=actionable,
        missing_fields=[] if actionable else ["description"],
        confidence=0.55 if actionable else 0.2,
    )
    return {
        **payload.model_dump(),
        "provider": "mock",
        "model": "deterministic-mock-v1",
        "is_mock": True,
        "fallback_reason": reason,
    }


class GroqProposalInterpreter:
    """Validated Groq client with retry/fallback behaviour."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _should_mock(self) -> tuple[bool, str]:
        if self.settings.llm_mode == "mock":
            return True, "BALADIYA_LLM_MODE=mock (intentional mock mode)."
        if not self.settings.groq_api_key:
            return True, "GROQ_API_KEY is not configured; deterministic mock used."
        return False, ""

    def interpret(self, text: str) -> dict[str, Any]:
        use_mock, reason = self._should_mock()
        if use_mock:
            return _deterministic_mock(text, reason)

        try:
            from groq import Groq
        except ImportError:
            return _deterministic_mock(
                text, "The 'groq' package is not installed; deterministic mock used."
            )

        last_error = ""
        for attempt in range(self.settings.groq_max_retries + 1):
            try:
                client = Groq(
                    api_key=self.settings.groq_api_key,
                    timeout=self.settings.groq_timeout_s,
                )
                completion = client.chat.completions.create(
                    model=self.settings.groq_model,
                    messages=[
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": build_user_prompt(text)},
                    ],
                    temperature=0.0,
                    max_tokens=400,
                    response_format={"type": "json_object"},
                )
                content = completion.choices[0].message.content or "{}"
                parsed = json.loads(content)
                validated = ProposalUnderstanding.model_validate(parsed)
                return {
                    **validated.model_dump(),
                    "provider": "groq",
                    "model": self.settings.groq_model,
                    "is_mock": False,
                    "fallback_reason": "",
                }
            except Exception as exc:  # provider, JSON or validation error
                last_error = f"{type(exc).__name__}: {exc}"
                retryable = type(exc).__name__ in {
                    "RateLimitError",
                    "APITimeoutError",
                    "APIConnectionError",
                    "InternalServerError",
                }
                if not retryable or attempt >= self.settings.groq_max_retries:
                    break
                time.sleep(min(2**attempt, 4))

        return _deterministic_mock(
            text,
            f"Groq call failed after retries; deterministic mock used. {last_error}",
        )


def build_interpreter(settings: Settings) -> GroqProposalInterpreter:
    return GroqProposalInterpreter(settings)
