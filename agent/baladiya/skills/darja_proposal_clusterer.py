"""Skill 1 - ``DarjaProposalClustererSkill``.

Responsibilities
----------------
* normalise Tunisian Derja (Latin/Arabizi) and French proposal text;
* classify the public-works category;
* rank semantically similar proposals;
* return structured candidate IDs and scores.

It never merges proposals automatically: ``auto_merge`` is always ``False`` and
``requires_validation`` tells the caller that a human/backend rule must confirm
the grouping.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from difflib import SequenceMatcher
from typing import Any, Iterable, Mapping

from .base import BaseAgentSkill, SkillError

# Arabizi digits commonly used in Tunisian Derja.
ARABIZI_MAP = {
    "9": "q",
    "7": "h",
    "3": "a",
    "5": "kh",
    "2": "a",
    "8": "gh",
    "4": "r",
}

CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "voirie": (
        "route",
        "tari9",
        "trik",
        "rue",
        "trottoir",
        "chaussee",
        "chaussée",
        "asphalte",
        "nid",
        "poule",
        "7foura",
        "voirie",
        "reparation",
        "réparation",
        "rond",
        "point",
    ),
    "education": (
        "ecole",
        "école",
        "madrasa",
        "lycee",
        "lycée",
        "college",
        "collège",
        "classe",
        "education",
        "éducation",
    ),
    "eclairage": (
        "eclairage",
        "éclairage",
        "lampadaire",
        "lampe",
        "lumiere",
        "lumière",
        "dhaw",
        "nour",
        "light",
    ),
    "dechets": (
        "dechet",
        "déchet",
        "dechets",
        "déchets",
        "poubelle",
        "ordure",
        "zbel",
        "zbela",
        "nadhafa",
        "collecte",
        "proprete",
        "propreté",
    ),
    "eau": (
        "eau",
        "fuite",
        "canalisation",
        "sonda",
        "sonde",
        "ma",
        "robinet",
        "assainissement",
    ),
    "espace_public": (
        "parc",
        "jardin",
        "espace",
        "vert",
        "place",
        "terrain",
        "salle",
        "culture",
        "culturel",
        "sport",
    ),
}

DERJA_MARKERS = (
    "n7eb",
    "nhebb",
    "bech",
    "mte3",
    "mta3",
    "fama",
    "chnowa",
    "kifech",
    "ya khouya",
    "khouya",
    "sallhou",
    "sala7",
    "yezzi",
    "barsha",
    "barcha",
    "taw",
    "haja",
    "el",
    "fel",
    "fi",
)

FRENCH_MARKERS = (
    "le ",
    "la ",
    "les ",
    "des ",
    "une ",
    "réparation",
    "reparation",
    "installation",
    "amélioration",
    "amelioration",
    "collecte",
    "école",
    "ecole",
    "municipal",
)

NUMBER_WITH_UNIT = re.compile(
    r"(?P<number>\d+(?:[.,]\d+)?)\s*(?P<unit>m2|m²|mètres?|metres?|m|km|lampadaires?|"
    r"points?\s+lumineux|sites?|écoles?|ecoles?|bennes?|trones?|tronçons?)\b",
    re.IGNORECASE,
)


def strip_accents(value: str) -> str:
    return "".join(
        char for char in unicodedata.normalize("NFKD", value) if not unicodedata.combining(char)
    )


def normalize_tokens(text: str) -> list[str]:
    """Lower-case, transliterate Arabizi digits, remove punctuation."""

    lowered = strip_accents(str(text)).lower()
    for digit, replacement in ARABIZI_MAP.items():
        lowered = lowered.replace(digit, replacement)
    lowered = re.sub(r"[^a-z\u0600-\u06FF ]+", " ", lowered)
    return [token for token in lowered.split() if token]


def _trigrams(tokens: Iterable[str]) -> set[str]:
    joined = " ".join(tokens)
    if len(joined) < 3:
        return {joined} if joined else set()
    return {joined[index : index + 3] for index in range(len(joined) - 2)}


def text_similarity(left: str, right: str) -> float:
    """Blend of trigram Jaccard, token overlap and sequence ratio.

    The blend is intentionally conservative; the caller applies the validation
    threshold before treating anything as a duplicate.
    """

    left_tokens, right_tokens = normalize_tokens(left), normalize_tokens(right)
    if not left_tokens or not right_tokens:
        return 0.0
    left_tri, right_tri = _trigrams(left_tokens), _trigrams(right_tokens)
    jaccard = len(left_tri & right_tri) / max(1, len(left_tri | right_tri))
    overlap = len(set(left_tokens) & set(right_tokens)) / max(
        1, len(set(left_tokens) | set(right_tokens))
    )
    sequence = SequenceMatcher(
        None, " ".join(left_tokens), " ".join(right_tokens)
    ).ratio()
    return round(max(jaccard, sequence, 0.5 * overlap + 0.5 * sequence), 4)


def detect_language(text: str) -> str:
    lowered = f" {strip_accents(str(text)).lower()} "
    has_arabic = bool(re.search(r"[\u0600-\u06FF]", text))
    has_arabizi = bool(re.search(r"[0-9]", text)) or any(
        f" {marker} " in lowered for marker in DERJA_MARKERS
    )
    has_french = any(marker in lowered for marker in FRENCH_MARKERS)
    if has_arabic and has_french:
        return "mixed"
    if has_arabic or has_arabizi:
        return "derja" if not has_french else "mixed"
    if has_french:
        return "fr"
    return "unknown"


def classify_category(text: str) -> str:
    tokens = set(normalize_tokens(text))
    joined = f" {' '.join(tokens)} "
    best, best_hits = "autre", 0
    for category, keywords in CATEGORY_KEYWORDS.items():
        hits = 0
        for keyword in keywords:
            normalized = " ".join(normalize_tokens(keyword))
            if normalized and (f" {normalized} " in joined or normalized in " ".join(tokens)):
                hits += 1
        if hits > best_hits:
            best, best_hits = category, hits
    return best


def extract_quantity(text: str, category: str = "autre") -> tuple[float, str]:
    match = NUMBER_WITH_UNIT.search(text)
    if match:
        number = float(match.group("number").replace(",", "."))
        unit = strip_accents(match.group("unit").lower()).replace("²", "2")
        if unit.startswith("lampadaire") or unit.startswith("point"):
            return number, "lampadaire"
        if unit.startswith("tron") or unit in {"m", "km"}:
            return number, "troncon"
        if unit.startswith("site") or unit.startswith("benne"):
            return number, "site"
        if unit.startswith("ecole") or unit.startswith("école"):
            return number, "ecole"
        return number, "m2"
    fallback = {
        "voirie": 500.0,
        "education": 400.0,
        "eclairage": 25.0,
        "dechets": 4.0,
        "eau": 100.0,
        "espace_public": 800.0,
        "autre": 100.0,
    }
    return fallback.get(category, 100.0), "lampadaire" if category == "eclairage" else "m2"


class DarjaProposalClustererSkill(BaseAgentSkill):
    name = "DarjaProposalClustererSkill"
    version = "1.0.0"
    description = (
        "Normalise Derja/French municipal proposals, classify them and rank "
        "similar candidates without auto-merging."
    )

    def execute(
        self,
        text: str,
        municipality_code: str = "KAS",
        known_proposals: Iterable[Mapping[str, Any]] = (),
        threshold: float = 0.55,
        top_k: int = 5,
        proposal_id: int | None = None,
    ) -> dict[str, Any]:
        if not isinstance(text, str) or len(text.strip()) < 3:
            raise SkillError("Proposal text must contain at least 3 characters.")
        if not 0 <= threshold <= 1:
            raise SkillError("threshold must be in [0, 1].")
        if top_k < 1:
            raise SkillError("top_k must be >= 1.")

        tokens = normalize_tokens(text)
        category = classify_category(text)
        quantity, unit = extract_quantity(text, category)
        candidates: list[dict[str, Any]] = []
        for candidate in known_proposals:
            other_id = int(candidate.get("id") or candidate.get("proposal_id") or 0)
            other_text = str(candidate.get("text") or candidate.get("title_darja") or "")
            if not other_text or (proposal_id is not None and other_id == proposal_id):
                continue
            score = text_similarity(text, other_text)
            if score >= threshold:
                candidates.append(
                    {
                        "proposal_id": other_id,
                        "public_id": str(candidate.get("public_id") or other_id),
                        "similarity": score,
                        "category": candidate.get("category") or classify_category(other_text),
                        "reason": "lexical + sequence similarity",
                    }
                )
        candidates.sort(key=lambda item: (-item["similarity"], item["proposal_id"]))
        candidates = candidates[:top_k]
        fingerprint = hashlib.sha256(
            f"{municipality_code}|{' '.join(tokens)}".encode("utf-8")
        ).hexdigest()[:10]

        return {
            "skill": self.name,
            "version": self.version,
            "municipality_code": municipality_code,
            "language": detect_language(text),
            "category": category,
            "normalized_text": " ".join(tokens),
            "tokens": tokens,
            "quantity": quantity,
            "unit": unit,
            "candidates": candidates,
            "best_candidate": candidates[0] if candidates else None,
            "requires_validation": bool(candidates),
            "auto_merge": False,
            "cluster_id": f"CL-{fingerprint}",
            "threshold": threshold,
        }
