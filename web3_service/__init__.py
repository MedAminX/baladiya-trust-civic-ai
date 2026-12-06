"""Baladiya-Trust blockchain settlement service (Student 4).

The package keeps all Web3/Solidity integration isolated from Django, the
agent and the dashboard. It exposes a small Python service and an optional HTTP
bridge that Student 3's ``HttpSettlementAdapter`` can call.
"""

from .artifacts import export_abi, load_abi, load_artifact, load_bytecode
from .client import BlockchainConnectionError, LedgerClient, SettlementSubmissionError
from .commitments import (
    CommitmentError,
    ZERO_BYTES32,
    amount_tnd_to_millimes,
    build_approval_reference,
    build_commitment_hash,
    build_policy_exempt_reference,
    build_settlement_reference,
    ensure_bytes32,
    validate_project_reference,
)
from .deploy import Deployment, DeploymentError, deploy, load_latest_deployment
from .models import (
    SettlementInstruction,
    SettlementReceipt,
    SettlementValidationError,
    instruction_from_agent_payload,
)
from .service import SettlementService, service_from_env

__all__ = [
    "BlockchainConnectionError",
    "CommitmentError",
    "Deployment",
    "DeploymentError",
    "LedgerClient",
    "SettlementInstruction",
    "SettlementReceipt",
    "SettlementService",
    "SettlementSubmissionError",
    "SettlementValidationError",
    "ZERO_BYTES32",
    "amount_tnd_to_millimes",
    "build_approval_reference",
    "build_commitment_hash",
    "build_policy_exempt_reference",
    "build_settlement_reference",
    "deploy",
    "ensure_bytes32",
    "export_abi",
    "instruction_from_agent_payload",
    "load_abi",
    "load_artifact",
    "load_bytecode",
    "load_latest_deployment",
    "service_from_env",
    "validate_project_reference",
]
