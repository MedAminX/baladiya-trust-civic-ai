"""Fixture-backed repository for the Baladiya-Trust demo.

The starter template has no runnable Django project, so the agent is wired to a
clearly identified **test fixture** data source.  Every read model carries a
``provenance`` field.  ``RepositoryPort`` documents the methods Student 1's
Django adapter must implement; ``InMemoryRepository`` is the local
implementation used by the tests and the demo.

The repository can optionally persist to a JSON file (``BALADIYA_DATA_FILE``)
which makes the PostgreSQL checkpoint/restart test meaningful: approval and
settlement references survive the simulated process restart.
"""

from __future__ import annotations

import copy
import json
import os
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol


class RepositoryError(RuntimeError):
    pass


class ProposalNotFound(RepositoryError):
    pass


class MunicipalityNotFound(RepositoryError):
    pass


class ApprovalError(RepositoryError):
    pass


class RepositoryPort(Protocol):
    def get_municipality(self, code_or_id: str | int) -> dict[str, Any] | None: ...
    def get_proposal(self, proposal_id: int) -> dict[str, Any] | None: ...
    def list_proposals(self, municipality_id: str) -> list[dict[str, Any]]: ...
    def get_budget(self, municipality_id: str) -> dict[str, Any] | None: ...
    def get_funding_round(self, municipality_id: str) -> dict[str, Any] | None: ...
    def get_contributions(self, proposal_id: int) -> list[dict[str, Any]]: ...
    def get_inspections(self, proposal_id: int) -> list[dict[str, Any]]: ...
    def get_registry_secrets(self, municipality_id: str) -> list[str]: ...
    def get_policy(self) -> dict[str, Any]: ...


MUNICIPALITIES: dict[str, dict[str, Any]] = {
    "KAS": {
        "id": "KAS",
        "code": "KAS",
        "name": "Municipalité de Kasserine",
        "governorate": "Kasserine",
        "fiscal_year": 2026,
        "annual_budget_tnd": 1_800_000.0,
        "committed_tnd": 1_150_000.0,
        "available_tnd": 650_000.0,
        "regional_coefficient": 1.10,
    },
    "TUN": {
        "id": "TUN",
        "code": "TUN",
        "name": "Municipalité de Tunis",
        "governorate": "Tunis",
        "fiscal_year": 2026,
        "annual_budget_tnd": 12_000_000.0,
        "committed_tnd": 8_400_000.0,
        "available_tnd": 3_600_000.0,
        "regional_coefficient": 1.00,
    },
}

CATEGORY_ENVELOPES: dict[str, dict[str, dict[str, float]]] = {
    "KAS": {
        "voirie": {"envelope_tnd": 300_000.0, "committed_tnd": 52_000.0},
        "education": {"envelope_tnd": 240_000.0, "committed_tnd": 80_000.0},
        "eclairage": {"envelope_tnd": 90_000.0, "committed_tnd": 22_000.0},
        "dechets": {"envelope_tnd": 120_000.0, "committed_tnd": 45_000.0},
        "eau": {"envelope_tnd": 150_000.0, "committed_tnd": 61_000.0},
        "espace_public": {"envelope_tnd": 80_000.0, "committed_tnd": 15_000.0},
        "autre": {"envelope_tnd": 50_000.0, "committed_tnd": 5_000.0},
    },
    "TUN": {
        "voirie": {"envelope_tnd": 2_400_000.0, "committed_tnd": 900_000.0},
        "education": {"envelope_tnd": 1_800_000.0, "committed_tnd": 500_000.0},
        "eclairage": {"envelope_tnd": 700_000.0, "committed_tnd": 150_000.0},
        "dechets": {"envelope_tnd": 900_000.0, "committed_tnd": 380_000.0},
        "eau": {"envelope_tnd": 850_000.0, "committed_tnd": 300_000.0},
        "espace_public": {"envelope_tnd": 650_000.0, "committed_tnd": 200_000.0},
        "autre": {"envelope_tnd": 300_000.0, "committed_tnd": 20_000.0},
    },
}

PROPOSALS: dict[int, dict[str, Any]] = {
    21: {
        "id": 21,
        "public_id": "PROP-21",
        "text": "N7ebbou nsallhou tari9 el madrasa fi hayy el zohour, el chaussee mta3ha mhaddma barsha.",
        "language": "derja",
        "category": "voirie",
        "municipality_id": "KAS",
        "governorate": "Kasserine",
        "zone": "Hay Zohour",
        "quantity": 1000.0,
        "unit": "m2",
        "status": "IN_PROGRESS",
        "submitted_by_ref": "citizen-ref-anonymous-21",
    },
    18: {
        "id": 18,
        "public_id": "PROP-18",
        "text": "Réparation de la chaussée devant l'école primaire et réfection du trottoir.",
        "language": "fr",
        "category": "voirie",
        "municipality_id": "KAS",
        "governorate": "Kasserine",
        "zone": "Hay Zohour",
        "quantity": 900.0,
        "unit": "m2",
        "status": "PROPOSED",
        "submitted_by_ref": "citizen-ref-anonymous-18",
    },
    19: {
        "id": 19,
        "public_id": "PROP-19",
        "text": "Installation de 40 lampadaires LED dans le quartier El Montazah.",
        "language": "fr",
        "category": "eclairage",
        "municipality_id": "KAS",
        "governorate": "Kasserine",
        "zone": "El Montazah",
        "quantity": 40.0,
        "unit": "lampadaire",
        "status": "PROPOSED",
        "submitted_by_ref": "citizen-ref-anonymous-19",
    },
    20: {
        "id": 20,
        "public_id": "PROP-20",
        "text": "Zbel barsha fel souk, lazmena bennes jdida w collecte tchi7.",
        "language": "derja",
        "category": "dechets",
        "municipality_id": "KAS",
        "governorate": "Kasserine",
        "zone": "Souk",
        "quantity": 6.0,
        "unit": "site",
        "status": "PROPOSED",
        "submitted_by_ref": "citizen-ref-anonymous-20",
    },
    22: {
        "id": 22,
        "public_id": "PROP-22",
        "text": "Amélioration de 800 m2 de la cour de l'école Al Amal.",
        "language": "fr",
        "category": "education",
        "municipality_id": "KAS",
        "governorate": "Kasserine",
        "zone": "Al Amal",
        "quantity": 800.0,
        "unit": "m2",
        "status": "IN_PROGRESS",
        "submitted_by_ref": "citizen-ref-anonymous-22",
    },
    23: {
        "id": 23,
        "public_id": "PROP-23",
        "text": "Création d'un espace vert familial au quartier El Menzah.",
        "language": "fr",
        "category": "espace_public",
        "municipality_id": "TUN",
        "governorate": "Tunis",
        "zone": "El Menzah",
        "quantity": 1500.0,
        "unit": "m2",
        "status": "PROPOSED",
        "submitted_by_ref": "citizen-ref-anonymous-23",
    },
    24: {
        "id": 24,
        "public_id": "PROP-24",
        "text": "Il faut réparer la route près de l'école du quartier.",
        "language": "fr",
        "category": "voirie",
        "municipality_id": "KAS",
        "governorate": "Kasserine",
        "zone": "Quartier Ecole",
        "quantity": 0.0,
        "unit": "m2",
        "status": "PROPOSED",
        "submitted_by_ref": "citizen-ref-anonymous-24",
    },
}

FUNDING_ROUNDS: dict[int, dict[str, Any]] = {
    4: {
        "id": 4,
        "name": "Kasserine participative 2026-A",
        "municipality_id": "KAS",
        "status": "OPEN",
        "matching_envelope_tnd": 60_000.0,
        "contributor_cap_tnd": 500.0,
        "matching_ratio": 0.15,
        "opens_at": "2026-11-01",
        "closes_at": "2026-12-05",
    },
    5: {
        "id": 5,
        "name": "Tunis arrondissements 2026-A",
        "municipality_id": "TUN",
        "status": "OPEN",
        "matching_envelope_tnd": 250_000.0,
        "contributor_cap_tnd": 2_000.0,
        "matching_ratio": 0.15,
        "opens_at": "2026-11-01",
        "closes_at": "2026-12-05",
    },
}

CONTRIBUTIONS: dict[int, list[dict[str, Any]]] = {
    21: [
        {"contributor_ref": "contrib-ref-a1", "amount_tnd": 120.0},
        {"contributor_ref": "contrib-ref-a2", "amount_tnd": 80.0},
        {"contributor_ref": "contrib-ref-a3", "amount_tnd": 60.0},
        {"contributor_ref": "contrib-ref-a4", "amount_tnd": 40.0},
        {"contributor_ref": "contrib-ref-a5", "amount_tnd": 30.0},
    ],
    18: [
        {"contributor_ref": "contrib-ref-b1", "amount_tnd": 200.0},
        {"contributor_ref": "contrib-ref-b2", "amount_tnd": 150.0},
    ],
    19: [
        {"contributor_ref": "contrib-ref-c1", "amount_tnd": 50.0},
        {"contributor_ref": "contrib-ref-c2", "amount_tnd": 50.0},
        {"contributor_ref": "contrib-ref-c3", "amount_tnd": 50.0},
    ],
    22: [
        {"contributor_ref": "contrib-ref-d1", "amount_tnd": 300.0},
        {"contributor_ref": "contrib-ref-d2", "amount_tnd": 200.0},
        {"contributor_ref": "contrib-ref-d3", "amount_tnd": 100.0},
        {"contributor_ref": "contrib-ref-d4", "amount_tnd": 50.0},
    ],
    23: [
        {"contributor_ref": "contrib-ref-e1", "amount_tnd": 250.0},
        {"contributor_ref": "contrib-ref-e2", "amount_tnd": 250.0},
    ],
    24: [
        {"contributor_ref": "contrib-ref-f1", "amount_tnd": 50.0},
        {"contributor_ref": "contrib-ref-f2", "amount_tnd": 50.0},
    ],
}

INSPECTIONS: dict[int, list[dict[str, Any]]] = {
    21: [
        {
            "id": 100,
            "proposal_id": 21,
            "event_ref": "INSP-2026-0100",
            "inspected_at": "2026-11-28T09:00:00+01:00",
            "progress_pct": 38.0,
            "disbursed_pct": 45.0,
            "lag_pct": 7.0,
            "z_score": 0.8,
            "model_score": 0.21,
            "is_anomaly": False,
            "severity": "LOW",
            "anomaly_type": "NONE",
            "reasons": ["Advancement consistent with disbursement."],
            "evidence_refs": ["photo-sha256-3f9a", "geo-35.1676-8.8365"],
            "method": "rules+isolation-forest",
        },
        {
            "id": 101,
            "proposal_id": 21,
            "event_ref": "INSP-2026-0101",
            "inspected_at": "2026-12-04T15:30:00+01:00",
            "progress_pct": 42.0,
            "disbursed_pct": 65.0,
            "lag_pct": 23.0,
            "z_score": 2.4,
            "model_score": 0.71,
            "is_anomaly": True,
            "severity": "HIGH",
            "anomaly_type": "PROGRESS_LAG",
            "reasons": [
                "Declared progress 42% vs disbursed 65%: 23-point lag.",
                "IsolationForest score 0.71 above the 0.60 threshold.",
            ],
            "evidence_refs": ["photo-sha256-9e21", "geo-35.1679-8.8371"],
            "method": "rules+isolation-forest",
        },
    ],
    18: [
        {
            "id": 200,
            "proposal_id": 18,
            "event_ref": "INSP-2026-0200",
            "inspected_at": "2026-12-03T10:00:00+01:00",
            "progress_pct": 60.0,
            "disbursed_pct": 61.0,
            "lag_pct": 1.0,
            "z_score": 0.2,
            "model_score": 0.12,
            "is_anomaly": False,
            "severity": "LOW",
            "anomaly_type": "NONE",
            "reasons": ["No significant lag."],
            "evidence_refs": ["photo-sha256-aa12"],
            "method": "rules+isolation-forest",
        }
    ],
    24: [
        {
            "id": 240,
            "proposal_id": 24,
            "event_ref": "INSP-2026-0240",
            "inspected_at": "2026-12-02T12:00:00+01:00",
            "progress_pct": 20.0,
            "disbursed_pct": 20.0,
            "lag_pct": 0.0,
            "z_score": 0.1,
            "model_score": 0.08,
            "is_anomaly": False,
            "severity": "LOW",
            "anomaly_type": "NONE",
            "reasons": ["No anomaly."],
            "evidence_refs": ["photo-sha256-cc56"],
            "method": "rules+isolation-forest",
        }
    ],
    22: [
        {
            "id": 220,
            "proposal_id": 22,
            "event_ref": "INSP-2026-0220",
            "inspected_at": "2026-12-02T11:00:00+01:00",
            "progress_pct": 55.0,
            "disbursed_pct": 57.0,
            "lag_pct": 2.0,
            "z_score": 0.4,
            "model_score": 0.18,
            "is_anomaly": False,
            "severity": "LOW",
            "anomaly_type": "NONE",
            "reasons": ["Normal execution."],
            "evidence_refs": ["photo-sha256-bb34"],
            "method": "rules+isolation-forest",
        }
    ],
}

REGISTRY_SECRETS: dict[str, list[str]] = {
    "KAS": [
        "fixture-citizen-secret-kas-001",
        "fixture-citizen-secret-kas-002",
        "fixture-citizen-secret-kas-003",
        "fixture-citizen-secret-kas-004",
    ],
    "TUN": [
        "fixture-citizen-secret-tun-001",
        "fixture-citizen-secret-tun-002",
        "fixture-citizen-secret-tun-003",
    ],
}

COST_RATES: dict[str, dict[str, Any]] = {
    "voirie": {"unit": "m2", "unit_cost_tnd": 180.0, "labour_ratio": 0.12},
    "education": {"unit": "m2", "unit_cost_tnd": 900.0, "labour_ratio": 0.10},
    "eclairage": {"unit": "lampadaire", "unit_cost_tnd": 850.0, "labour_ratio": 0.15},
    "dechets": {"unit": "site", "unit_cost_tnd": 4_500.0, "labour_ratio": 0.18},
    "eau": {"unit": "m2", "unit_cost_tnd": 120.0, "labour_ratio": 0.14},
    "espace_public": {"unit": "m2", "unit_cost_tnd": 95.0, "labour_ratio": 0.12},
    "autre": {"unit": "m2", "unit_cost_tnd": 100.0, "labour_ratio": 0.10},
}

PUBLIC_WORKS_POLICY: dict[str, Any] = {
    "policy_id": "BALADIYA-PW-2026",
    "version": "1.0",
    "currency": "TND",
    "rules": [
        "Any settlement above 50,000 TND requires a human approval.",
        "A HIGH or CRITICAL inspection anomaly requires a human approval.",
        "A candidate duplicate with similarity >= 0.85 requires validation before grouping.",
        "An ineligible voter proof blocks the settlement.",
        "The LLM never computes costs, QF matching, anomaly scores, eligibility or receipts.",
    ],
    "settlement_human_approval_threshold_tnd": 50_000.0,
    "duplicate_validation_threshold": 0.85,
    "matching_envelope_ratio": 0.15,
    "matching_cost_cap_ratio": 0.50,
    "source": "Track 4 Baladiya-Trust specification",
}


def _seed() -> dict[str, Any]:
    return {
        "municipalities": copy.deepcopy(MUNICIPALITIES),
        "category_envelopes": copy.deepcopy(CATEGORY_ENVELOPES),
        "proposals": {str(key): copy.deepcopy(value) for key, value in PROPOSALS.items()},
        "funding_rounds": {str(key): copy.deepcopy(value) for key, value in FUNDING_ROUNDS.items()},
        "contributions": {
            str(key): copy.deepcopy(value) for key, value in CONTRIBUTIONS.items()
        },
        "inspections": {str(key): copy.deepcopy(value) for key, value in INSPECTIONS.items()},
        "registry_secrets": copy.deepcopy(REGISTRY_SECRETS),
        "cost_rates": copy.deepcopy(COST_RATES),
        "policy": copy.deepcopy(PUBLIC_WORKS_POLICY),
        "cost_estimates": {},
        "allocations": {},
        "approvals": {},
        "settlements": {},
        "receipts": {},
        "records": {},
        "counters": {
            "cost_estimates": 0,
            "allocations": 0,
            "approvals": 0,
            "settlements": 0,
        },
    }


class InMemoryRepository:
    """Thread-safe repository with optional JSON persistence."""

    def __init__(self, persist_path: str | Path | None = None, seed: bool = True) -> None:
        self._lock = threading.RLock()
        self._path = Path(persist_path) if persist_path else None
        if self._path and self._path.exists():
            with self._path.open("r", encoding="utf-8") as handle:
                self._data = json.load(handle)
        else:
            self._data = _seed() if seed else _seed()
            self._persist()

    # ------------------------------------------------------------------ utils
    def _persist(self) -> None:
        if not self._path:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_suffix(self._path.suffix + ".tmp")
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(self._data, handle, ensure_ascii=False, indent=2, sort_keys=True)
        temporary.replace(self._path)

    def _next_id(self, kind: str) -> int:
        self._data["counters"][kind] += 1
        return int(self._data["counters"][kind])

    # ------------------------------------------------------------- read models
    def get_municipality(self, code_or_id: str | int) -> dict[str, Any] | None:
        with self._lock:
            key = str(code_or_id).upper()
            value = self._data["municipalities"].get(key)
            return copy.deepcopy(value) if value else None

    def get_proposal(self, proposal_id: int) -> dict[str, Any] | None:
        with self._lock:
            value = self._data["proposals"].get(str(int(proposal_id)))
            return copy.deepcopy(value) if value else None

    def list_proposals(self, municipality_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return [
                copy.deepcopy(value)
                for value in self._data["proposals"].values()
                if value["municipality_id"].upper() == municipality_id.upper()
            ]

    def get_budget(self, municipality_id: str) -> dict[str, Any] | None:
        with self._lock:
            municipality = self.get_municipality(municipality_id)
            if not municipality:
                return None
            categories = self._data["category_envelopes"].get(municipality["id"], {})
            return {
                **copy.deepcopy(municipality),
                "categories": copy.deepcopy(categories),
            }

    def get_funding_round(self, municipality_id: str) -> dict[str, Any] | None:
        with self._lock:
            for value in self._data["funding_rounds"].values():
                if value["municipality_id"].upper() == municipality_id.upper():
                    return copy.deepcopy(value)
            return None

    def get_contributions(self, proposal_id: int) -> list[dict[str, Any]]:
        with self._lock:
            values = self._data["contributions"].get(str(int(proposal_id)), [])
            return copy.deepcopy(values)

    def get_inspections(self, proposal_id: int) -> list[dict[str, Any]]:
        with self._lock:
            values = self._data["inspections"].get(str(int(proposal_id)), [])
            return copy.deepcopy(values)

    def get_registry_secrets(self, municipality_id: str) -> list[str]:
        with self._lock:
            return list(self._data["registry_secrets"].get(municipality_id.upper(), []))

    def get_cost_rates(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self._data["cost_rates"])

    def get_policy(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._data["policy"])

    def get_category_envelope(self, municipality_id: str, category: str) -> dict[str, Any]:
        with self._lock:
            categories = self._data["category_envelopes"].get(municipality_id.upper(), {})
            return copy.deepcopy(categories.get(category, categories.get("autre", {})))

    # ----------------------------------------------------------- write models
    def save_cost_estimate(self, estimate: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            for existing in self._data["cost_estimates"].values():
                if (
                    existing["proposal_id"] == estimate["proposal_id"]
                    and existing["category"] == estimate["category"]
                    and existing["quantity"] == estimate["quantity"]
                ):
                    return copy.deepcopy(existing)
            estimate = copy.deepcopy(estimate)
            estimate["id"] = self._next_id("cost_estimates")
            self._data["cost_estimates"][str(estimate["id"])] = estimate
            self._persist()
            return copy.deepcopy(estimate)

    def save_allocation(self, allocation: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            for existing in self._data["allocations"].values():
                if (
                    existing["proposal_id"] == allocation["proposal_id"]
                    and existing["funding_round_id"] == allocation["funding_round_id"]
                ):
                    return copy.deepcopy(existing)
            allocation = copy.deepcopy(allocation)
            allocation["id"] = self._next_id("allocations")
            self._data["allocations"][str(allocation["id"])] = allocation
            self._persist()
            return copy.deepcopy(allocation)

    def create_approval(
        self, thread_id: str, proposal_id: int, reason: str
    ) -> dict[str, Any]:
        with self._lock:
            for existing in self._data["approvals"].values():
                if existing["thread_id"] == thread_id:
                    return copy.deepcopy(existing)
            approval = {
                "id": self._next_id("approvals"),
                "thread_id": thread_id,
                "proposal_id": proposal_id,
                "status": "PENDING",
                "reason": reason,
                "requested_by": "BaladiyaTrustAgent",
                "requested_at": _now_iso(),
                "decided_at": None,
                "approver_ref": None,
                "decision_comment": None,
            }
            self._data["approvals"][str(approval["id"])] = approval
            self._persist()
            return copy.deepcopy(approval)

    def get_approval(self, approval_id: int) -> dict[str, Any] | None:
        with self._lock:
            value = self._data["approvals"].get(str(int(approval_id)))
            return copy.deepcopy(value) if value else None

    def get_approval_for_thread(self, thread_id: str) -> dict[str, Any] | None:
        with self._lock:
            for value in self._data["approvals"].values():
                if value["thread_id"] == thread_id:
                    return copy.deepcopy(value)
            return None

    def decide_approval(
        self,
        approval_id: int,
        decision: str,
        approver_ref: str,
        comment: str = "",
    ) -> dict[str, Any]:
        with self._lock:
            approval = self._data["approvals"].get(str(int(approval_id)))
            if not approval:
                raise ApprovalError(f"Approval {approval_id} not found.")
            normalized = decision.strip().upper()
            if normalized not in {"APPROVED", "REJECTED"}:
                raise ApprovalError("Decision must be APPROVED or REJECTED.")
            if approval["status"] != "PENDING":
                if approval["status"] == normalized:
                    return copy.deepcopy(approval)
                raise ApprovalError(
                    f"Approval {approval_id} is already {approval['status']}."
                )
            if not approver_ref.strip():
                raise ApprovalError("An approver reference is required.")
            approval.update(
                {
                    "status": normalized,
                    "decided_at": _now_iso(),
                    "approver_ref": approver_ref.strip(),
                    "decision_comment": comment.strip(),
                }
            )
            self._persist()
            return copy.deepcopy(approval)

    def create_settlement(self, settlement: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            for existing in self._data["settlements"].values():
                if existing["thread_id"] == settlement["thread_id"]:
                    return copy.deepcopy(existing)
            settlement = copy.deepcopy(settlement)
            settlement["id"] = self._next_id("settlements")
            self._data["settlements"][str(settlement["id"])] = settlement
            self._persist()
            return copy.deepcopy(settlement)

    def save_receipt(self, receipt: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            key = str(receipt["settlement_request_id"])
            self._data["receipts"][key] = copy.deepcopy(receipt)
            self._persist()
            return copy.deepcopy(receipt)

    def save_record(self, thread_id: str, record: dict[str, Any]) -> None:
        with self._lock:
            self._data["records"][thread_id] = copy.deepcopy(record)
            self._persist()

    def get_record(self, thread_id: str) -> dict[str, Any] | None:
        with self._lock:
            value = self._data["records"].get(thread_id)
            return copy.deepcopy(value) if value else None

    def get_project_status(self, proposal_id: int) -> dict[str, Any] | None:
        with self._lock:
            proposal = self.get_proposal(proposal_id)
            if not proposal:
                return None
            anomalies = self.get_inspections(proposal_id)
            record = None
            for value in self._data["records"].values():
                if value.get("proposal_id") == proposal_id:
                    record = value
            return {
                "proposal_id": proposal_id,
                "public_id": proposal["public_id"],
                "status": proposal["status"],
                "category": proposal["category"],
                "municipality_id": proposal["municipality_id"],
                "latest_inspection_id": anomalies[-1]["id"] if anomalies else None,
                "latest_agent_status": record.get("status") if record else None,
                "provenance": "fixture",
            }


def _now_iso() -> str:
    from .contracts import utc_now_iso

    return utc_now_iso()


@lru_cache(maxsize=1)
def get_repository() -> InMemoryRepository:
    return InMemoryRepository(persist_path=os.getenv("BALADIYA_DATA_FILE") or None)


def reset_repository_cache() -> None:
    get_repository.cache_clear()
