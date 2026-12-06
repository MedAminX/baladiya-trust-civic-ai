from __future__ import annotations

import json

import pytest

from agent.baladiya.skills import (
    DarjaProposalClustererSkill,
    QuadraticFundingMathSkill,
    SkillError,
    ZKSoulboundResidencyVoterSkill,
)


def test_darja_skill_normalises_and_classifies():
    skill = DarjaProposalClustererSkill()
    result = skill.execute(
        "N7ebbou nsallhou tari9 el madrasa fi hayy el zohour",
        municipality_code="KAS",
    )
    assert result["language"] == "derja"
    assert result["category"] == "voirie"
    assert result["auto_merge"] is False
    assert "route" in result["normalized_text"] or "tariq" in result["normalized_text"]


def test_darja_skill_finds_candidates_and_never_auto_merges():
    skill = DarjaProposalClustererSkill()
    known = [
        {
            "id": 18,
            "public_id": "PROP-18",
            "text": "Réparation de la chaussée devant l'école primaire.",
            "category": "voirie",
        },
        {
            "id": 19,
            "public_id": "PROP-19",
            "text": "Installation de lampadaires LED.",
            "category": "eclairage",
        },
    ]
    result = skill.execute(
        "Réparation de la route devant l'école primaire",
        municipality_code="KAS",
        known_proposals=known,
        threshold=0.4,
    )
    assert result["candidates"]
    assert result["candidates"][0]["proposal_id"] == 18
    assert result["requires_validation"] is True
    assert result["auto_merge"] is False


def test_darja_skill_rejects_short_text():
    with pytest.raises(SkillError):
        DarjaProposalClustererSkill().execute("ab")


def test_qf_guide_edge_cases():
    skill = QuadraticFundingMathSkill()
    three_by_one = skill.execute([1, 1, 1], envelope_tnd=100)
    assert three_by_one["raw_matching_millimes"] == 5649
    assert three_by_one["matching_millimes"] == 5649
    assert three_by_one["capped"] is False
    # Exact rational value is 6 TND; the integer-isqrt allocation is documented.
    assert three_by_one["exact_matching_tnd"] == 6.0

    single_three = skill.execute([3], envelope_tnd=100)
    assert single_three["raw_matching_millimes"] == 0


def test_qf_envelope_cap_and_contributor_cap():
    skill = QuadraticFundingMathSkill()
    capped = skill.execute([1, 1, 1], envelope_tnd=5)
    assert capped["raw_matching_millimes"] == 5649
    assert capped["matching_millimes"] == 5000
    assert capped["capped"] is True

    per_contributor = skill.execute([100, 100], envelope_tnd=1000, contributor_cap_tnd=50)
    assert per_contributor["contributions_tnd"] == [50.0, 50.0]
    assert per_contributor["raw_matching_millimes"] == 98_916


def test_qf_validation_errors():
    skill = QuadraticFundingMathSkill()
    with pytest.raises(SkillError):
        skill.execute([-1, 1], envelope_tnd=100)
    with pytest.raises(SkillError):
        skill.execute([1], envelope_tnd=-5)
    with pytest.raises(SkillError):
        skill.execute([float("nan")], envelope_tnd=100)


def test_qf_empty_contributions_are_zero():
    result = QuadraticFundingMathSkill().execute([], envelope_tnd=100)
    assert result["matching_millimes"] == 0
    assert result["contributor_count"] == 0


def test_zk_skill_returns_commitment_not_a_zk_proof_and_hides_secret():
    registry = [
        "secret-001",
        "secret-002",
        "secret-003",
        "secret-004",
    ]
    skill = ZKSoulboundResidencyVoterSkill()
    result = skill.execute(
        citizen_secret="secret-002",
        municipality_id="KAS",
        proposal_id=21,
        registry_secrets=registry,
    )
    assert result["eligible"] is True
    assert result["is_zero_knowledge"] is False
    assert result["proof_type"] == "salted-sha256-merkle-membership"
    assert result["nullifier_used"] is False
    dumped = json.dumps(result)
    assert "secret-002" not in dumped
    assert result["merkle_path"]


def test_zk_skill_rejects_non_member_and_replay():
    registry = ["secret-001", "secret-002"]
    skill = ZKSoulboundResidencyVoterSkill()
    outsider = skill.execute(
        citizen_secret="secret-999",
        municipality_id="KAS",
        proposal_id=21,
        registry_secrets=registry,
    )
    assert outsider["eligible"] is False
    assert outsider["reason"] == "RESIDENCY_NOT_IN_REGISTRY"

    first = skill.execute("secret-001", "KAS", 21, registry)
    replay = skill.execute(
        "secret-001", "KAS", 21, registry, used_nullifiers=[first["nullifier"]]
    )
    assert replay["eligible"] is False
    assert replay["nullifier_used"] is True
    assert replay["reason"] == "NULLIFIER_REPLAY"
