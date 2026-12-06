"""Typed contracts shared by the LangGraph workflow, the FastMCP server and the
dashboard/backend integration.

The JSON payloads deliberately carry **references** (IDs, hashes, counts)
instead of citizen personal data.  Monetary values are expressed in TND with
two decimals, except Quadratic Funding where integer *millimes* are used to
guarantee reproducibility.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class WorkflowStatus(str, Enum):
    RECEIVED = "RECEIVED"
    PARSED = "PARSED"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    INVALID_PROPOSAL = "INVALID_PROPOSAL"
    CLUSTERED = "CLUSTERED"
    BUDGET_RETRIEVED = "BUDGET_RETRIEVED"
    COST_ESTIMATED = "COST_ESTIMATED"
    FUNDING_ALLOCATED = "FUNDING_ALLOCATED"
    INSPECTION_ANALYZED = "INSPECTION_ANALYZED"
    ELIGIBILITY_VERIFIED = "ELIGIBILITY_VERIFIED"
    AWAITING_HUMAN_APPROVAL = "AWAITING_HUMAN_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    SETTLEMENT_PREPARED = "SETTLEMENT_PREPARED"
    SETTLED = "SETTLED"
    INELIGIBLE = "INELIGIBLE"
    BLOCKED = "BLOCKED"
    FAILED = "FAILED"


class ApprovalStatus(str, Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    NOT_REQUIRED = "NOT_REQUIRED"
    EXPIRED = "EXPIRED"


class Severity(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class ProofType(str, Enum):
    MERKLE_MEMBERSHIP_COMMITMENT = "salted-sha256-merkle-membership"
    NONE = "none"


class DataProvenance(str, Enum):
    FIXTURE = "fixture"
    DJANGO_API = "django-api"
    GRPC_ML = "grpc-ml"
    BLOCKCHAIN = "blockchain"
    MOCK = "mock"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ProposalRecord(StrictModel):
    id: int = Field(gt=0)
    public_id: str
    text: str = Field(min_length=3)
    language: Literal["derja", "fr", "mixed", "unknown"] = "unknown"
    category: str = "autre"
    municipality_id: str
    governorate: str
    zone: str = ""
    quantity: float = Field(default=0.0, ge=0)
    unit: str = "m2"
    status: str = "PROPOSED"
    submitted_by_ref: str = Field(
        default="citizen-ref-anonymous", description="Pseudonymous reference only, never PII."
    )
    created_at: str = Field(default_factory=utc_now_iso)


class SimilarCandidate(StrictModel):
    proposal_id: int
    public_id: str
    similarity: float = Field(ge=0, le=1)
    category: str
    reason: str = ""


class ParsedProposal(StrictModel):
    proposal_id: int
    language: Literal["derja", "fr", "mixed", "unknown"]
    category: str
    municipality_id: str
    governorate: str
    zone: str = ""
    quantity: float = Field(default=0.0, ge=0)
    unit: str = "m2"
    normalized_text: str
    summary_fr: str = ""
    actionable: bool = True
    missing_fields: list[str] = Field(default_factory=list)
    llm_provider: str = "deterministic"
    llm_model: str = "rules"
    llm_is_mock: bool = True
    confidence: float = Field(default=0.0, ge=0, le=1)


class BudgetContext(StrictModel):
    municipality_id: str
    municipality_name: str
    governorate: str
    fiscal_year: int
    annual_budget_tnd: float = Field(ge=0)
    committed_tnd: float = Field(ge=0)
    available_tnd: float = Field(ge=0)
    category: str
    category_envelope_tnd: float = Field(ge=0)
    category_committed_tnd: float = Field(ge=0)
    category_available_tnd: float = Field(ge=0)
    currency: Literal["TND"] = "TND"
    provenance: DataProvenance = DataProvenance.FIXTURE


class FundingRound(StrictModel):
    id: int = Field(gt=0)
    name: str
    municipality_id: str
    status: Literal["OPEN", "CLOSED", "SETTLED"] = "OPEN"
    matching_envelope_tnd: float = Field(ge=0)
    contributor_cap_tnd: float = Field(gt=0)
    matching_ratio: float = Field(ge=0, le=1)
    opens_at: str = ""
    closes_at: str = ""


class Contribution(StrictModel):
    contributor_ref: str
    amount_tnd: float = Field(gt=0)
    nullifier: str = ""
    provenance: DataProvenance = DataProvenance.FIXTURE


class CostEstimate(StrictModel):
    id: int = Field(gt=0)
    proposal_id: int
    category: str
    quantity: float = Field(ge=0)
    unit: str
    unit_cost_tnd: float = Field(ge=0)
    regional_coefficient: float = Field(gt=0)
    labour_tnd: float = Field(ge=0, default=0.0)
    other_costs_tnd: float = Field(ge=0, default=0.0)
    total_tnd: float = Field(ge=0)
    formula: str
    price_source: str
    provenance: DataProvenance = DataProvenance.FIXTURE
    created_at: str = Field(default_factory=utc_now_iso)


class QuadraticFundingResult(StrictModel):
    id: int = Field(gt=0)
    funding_round_id: int
    proposal_id: int
    contributions_tnd: list[float]
    contributor_count: int = Field(ge=0)
    total_contributed_tnd: float = Field(ge=0)
    raw_matching_millimes: int = Field(ge=0)
    matching_millimes: int = Field(ge=0)
    matching_tnd: float = Field(ge=0)
    envelope_tnd: float = Field(ge=0)
    capped: bool
    formula: str
    rounding: Literal["integer-isqrt", "decimal-half-up"] = "integer-isqrt"
    provenance: DataProvenance = DataProvenance.FIXTURE
    created_at: str = Field(default_factory=utc_now_iso)


class InspectionEvent(StrictModel):
    id: int = Field(gt=0)
    proposal_id: int
    event_ref: str
    inspected_at: str
    progress_pct: float = Field(ge=0, le=100)
    disbursed_pct: float = Field(ge=0, le=100)
    lag_pct: float = Field(ge=0)
    z_score: float
    model_score: float = 0.0
    is_anomaly: bool
    severity: Severity = Severity.LOW
    anomaly_type: str = "NONE"
    reasons: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    method: str = "rules"
    provenance: DataProvenance = DataProvenance.FIXTURE


class AnomalyResult(StrictModel):
    proposal_id: int
    event_ids: list[int] = Field(default_factory=list)
    latest_event_id: int | None = None
    is_anomaly: bool = False
    severity: Severity = Severity.LOW
    anomaly_type: str = "NONE"
    score: float = 0.0
    reasons: list[str] = Field(default_factory=list)
    requires_approval: bool = False
    provenance: DataProvenance = DataProvenance.FIXTURE
    explanation: str = ""


class EligibilityResult(StrictModel):
    eligible: bool
    proposal_id: int
    municipality_id: str
    proof_type: ProofType = ProofType.NONE
    is_zero_knowledge: bool = False
    commitment: str = ""
    nullifier: str = ""
    registry_root: str = ""
    merkle_path: list[str] = Field(default_factory=list)
    nullifier_used: bool = False
    method: str = ""
    caveat: str = ""
    reason: str = ""
    provenance: DataProvenance = DataProvenance.FIXTURE


class ApprovalRequest(StrictModel):
    id: int = Field(gt=0)
    thread_id: str
    proposal_id: int
    status: ApprovalStatus = ApprovalStatus.PENDING
    reason: str
    requested_by: str = "BaladiyaTrustAgent"
    requested_at: str = Field(default_factory=utc_now_iso)
    decided_at: str | None = None
    approver_ref: str | None = None
    decision_comment: str | None = None


class SettlementRequest(StrictModel):
    id: int = Field(gt=0)
    thread_id: str
    proposal_id: int
    approval_id: int = Field(ge=0, description="0 when human approval is not required.")
    cost_estimate_id: int | None = None
    funding_allocation_id: int | None = None
    amount_tnd: float = Field(ge=0)
    currency: Literal["TND"] = "TND"
    recipient_ref: str = "municipality-treasury"
    status: Literal[
        "PREPARED", "SUBMITTED", "CONFIRMED", "FAILED", "BLOCKED"
    ] = "PREPARED"
    commitment: str = ""
    created_at: str = Field(default_factory=utc_now_iso)


class BlockchainReceipt(StrictModel):
    settlement_request_id: int
    tx_hash: str
    status: Literal["CONFIRMED", "FAILED", "PENDING", "NOT_SUBMITTED"]
    block_number: int | None = None
    chain_id: int | None = None
    contract_address: str = ""
    provenance: DataProvenance = DataProvenance.FIXTURE
    mocked: bool = True
    confirmed_at: str | None = None
    error: str = ""


class AgentError(StrictModel):
    code: str
    message: str
    node: str
    recoverable: bool = False
    occurred_at: str = Field(default_factory=utc_now_iso)


class WorkflowStep(StrictModel):
    node: str
    status: str
    at: str = Field(default_factory=utc_now_iso)
    details: dict[str, Any] = Field(default_factory=dict)


class AgentResult(StrictModel):
    """Stable output contract proposed to Student 5 (dashboard) and Student 1."""

    contract_version: str = "1.0"
    thread_id: str
    proposal_id: int
    status: WorkflowStatus
    current_step: str
    cost_estimate_id: int | None = None
    funding_allocation_id: int | None = None
    anomaly_event_id: int | None = None
    approval_required: bool = False
    approval_id: int | None = None
    approval_status: ApprovalStatus = ApprovalStatus.NOT_REQUIRED
    settlement_request_id: int | None = None
    tx_hash: str | None = None
    explanation: str = ""
    errors: list[AgentError] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    steps_count: int = 0
    mocked_components: list[str] = Field(default_factory=list)
    generated_at: str = Field(default_factory=utc_now_iso)


class ProposalUnderstanding(StrictModel):
    """Strict JSON schema requested from Groq.

    The model is only allowed to interpret language/actionability and propose a
    short French summary.  It is *never* allowed to produce costs, QF results,
    anomaly scores, approvals or transaction hashes.
    """

    language: Literal["derja", "fr", "mixed", "unknown"]
    category: Literal[
        "voirie", "education", "eclairage", "dechets", "eau", "espace_public", "autre"
    ]
    summary_fr: str = Field(min_length=3, max_length=400)
    location_hint: str = Field(default="", max_length=120)
    is_actionable: bool = True
    missing_fields: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)

    @field_validator("summary_fr")
    @classmethod
    def _no_financial_claims(cls, value: str) -> str:
        lowered = value.lower()
        forbidden = ("tnd", "dinar", "millime", "coût exact", "matching", "hash 0x")
        if any(token in lowered for token in forbidden):
            raise ValueError(
                "The LLM summary must not contain financial figures or transaction data."
            )
        return value


class HealthReport(StrictModel):
    status: Literal["ok", "degraded"] = "ok"
    checkpoint_backend: str
    llm_mode: str
    llm_is_mock: bool
    settlement_mode: str
    details: dict[str, Any] = Field(default_factory=dict)
