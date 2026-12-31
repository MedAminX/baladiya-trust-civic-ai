"""Web3.py client for ``TuniSovereignLedger``.

The client never returns ``CONFIRMED`` until it has:
1. received a transaction receipt,
2. verified ``receipt.status == 1``,
3. found the matching ``SettlementRecorded`` event in the receipt logs.

A locally computed hash without a real transaction is **not** a blockchain
receipt and is never reported as one.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from web3 import Web3
from web3.exceptions import ContractLogicError, TimeExhausted, Web3Exception

from .artifacts import load_abi
from .commitments import ensure_bytes32
from .models import (
    SettlementInstruction,
    SettlementReceipt,
    SettlementValidationError,
    utc_now_iso,
)

# Custom error selectors from TuniSovereignLedger.sol (keccak4 of the signature).
CONTRACT_ERRORS = {
    "0x82b42900": "Unauthorized",
    "0xe6c4247b": "InvalidAddress",
    "0xc06789fa": "InvalidCommitment",
    "0x6047b3cd": "InvalidSettlementReference",
    "0xbd132891": "InvalidApprovalReference",
    "0x5566ec38": "InvalidProjectReference",
    "0x2c5211c6": "InvalidAmount",
    "0xe43a58fa": "DuplicateCommitment",
    "0x70e2b5dc": "DuplicateSettlement",
    "0x0b9e631b": "SettlementNotFound",
}


def describe_contract_error(message: str) -> str:
    """Add the Solidity custom-error name when a selector is present."""

    lowered = message.lower()
    for selector, name in CONTRACT_ERRORS.items():
        if selector in lowered:
            return f"{name}() [{selector}]: the contract rejected the settlement."
    return message


class BlockchainConnectionError(RuntimeError):
    pass


class SettlementSubmissionError(RuntimeError):
    pass


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


class LedgerClient:
    """Thin, testable adapter around the deployed smart contract."""

    def __init__(
        self,
        *,
        rpc_url: str | None = None,
        contract_address: str | None = None,
        private_key: str | None = None,
        abi_path: Path | None = None,
        timeout_s: float | None = None,
        chain_id: int | None = None,
    ) -> None:
        self.rpc_url = rpc_url or _env("WEB3_RPC_URL", "http://localhost:8545")
        self.contract_address = contract_address or _env(
            "WEB3_CONTRACT_ADDRESS"
        ) or _env("CONTRACT_ADDRESS")
        self.private_key = private_key or _env("WEB3_PRIVATE_KEY") or _env(
            "AGENT_PRIVATE_KEY"
        )
        self.abi_path = abi_path
        self.timeout_s = float(
            timeout_s
            if timeout_s is not None
            else _env("WEB3_RECEIPT_TIMEOUT_S", "60")
        )
        self.chain_id = (
            int(chain_id)
            if chain_id is not None
            else int(_env("WEB3_CHAIN_ID", "0") or 0)
        )
        self._w3: Web3 | None = None
        self._abi: list[dict[str, Any]] | None = None

    # --------------------------------------------------------------- connection
    @property
    def w3(self) -> Web3:
        if self._w3 is None:
            self._w3 = Web3(
                Web3.HTTPProvider(
                    self.rpc_url,
                    request_kwargs={"timeout": self.timeout_s},
                )
            )
        return self._w3

    def is_connected(self) -> bool:
        try:
            return bool(self.w3.is_connected())
        except Exception:
            return False

    def require_connected(self) -> None:
        if not self.is_connected():
            raise BlockchainConnectionError(
                f"Cannot reach the JSON-RPC endpoint at {self.rpc_url}."
            )

    @property
    def abi(self) -> list[dict[str, Any]]:
        if self._abi is None:
            self._abi = load_abi(self.abi_path)
        return self._abi

    @property
    def account(self) -> Any:
        if not self.private_key:
            raise SettlementValidationError(
                "WEB3_PRIVATE_KEY is not configured; cannot sign a settlement."
            )
        return self.w3.eth.account.from_key(self.private_key)

    def _checksum_address(self, value: str) -> str:
        if not value or not Web3.is_address(value):
            raise SettlementValidationError(
                "A valid WEB3_CONTRACT_ADDRESS (0x...) is required."
            )
        return Web3.to_checksum_address(value)

    @property
    def contract(self) -> Any:
        return self.w3.eth.contract(
            address=self._checksum_address(self.contract_address),
            abi=self.abi,
        )

    def health(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "status": "unknown",
            "rpc_url": self.rpc_url,
            "contract_address": self.contract_address,
            "connected": False,
            "chain_id": None,
            "block_number": None,
            "contract_code_present": False,
            "signer": None,
            "error": "",
        }
        try:
            if not self.is_connected():
                payload["status"] = "unreachable"
                payload["error"] = "JSON-RPC endpoint is not reachable."
                return payload
            payload["connected"] = True
            payload["chain_id"] = int(self.w3.eth.chain_id)
            payload["block_number"] = int(self.w3.eth.block_number)
            if self.contract_address and Web3.is_address(self.contract_address):
                checksum = Web3.to_checksum_address(self.contract_address)
                payload["contract_code_present"] = bool(
                    self.w3.eth.get_code(checksum)
                )
            if self.private_key:
                payload["signer"] = self.account.address
            payload["status"] = (
                "ok" if payload["contract_code_present"] else "degraded"
            )
        except Exception as exc:  # pragma: no cover - environment dependent
            payload["status"] = "error"
            payload["error"] = f"{type(exc).__name__}: {exc}"
        return payload

    # ------------------------------------------------------------------ writes
    def record_settlement(self, instruction: SettlementInstruction) -> SettlementReceipt:
        """Submit one settlement and return a receipt only after verification."""

        try:
            instruction = instruction.validate()
        except (SettlementValidationError, ValueError) as exc:
            return self._failed(
                instruction,
                f"Invalid settlement instruction: {exc}",
                status="BLOCKED",
            )

        base = {
            "commitment_hash": instruction.commitment_hash,
            "project_reference": instruction.project_reference,
            "amount_millimes": instruction.amount_millimes,
            "settlement_reference": instruction.settlement_reference,
            "approval_reference": instruction.approval_reference,
        }

        if not self.contract_address:
            return self._failed(
                instruction,
                "WEB3_CONTRACT_ADDRESS is not configured; settlement was not submitted.",
                status="BLOCKED",
                **base,
            )
        if not self.private_key:
            return self._failed(
                instruction,
                "WEB3_PRIVATE_KEY is not configured; settlement was not submitted.",
                status="BLOCKED",
                **base,
            )
        if not self.is_connected():
            return self._failed(
                instruction,
                f"JSON-RPC endpoint {self.rpc_url} is unreachable; settlement was not submitted.",
                **base,
            )

        try:
            w3 = self.w3
            account = self.account
            contract = self.contract
            commitment = Web3.to_bytes(hexstr=instruction.commitment_hash)
            settlement_ref = Web3.to_bytes(hexstr=instruction.settlement_reference)
            approval_ref = Web3.to_bytes(hexstr=instruction.approval_reference)

            nonce = w3.eth.get_transaction_count(account.address, "pending")
            gas_price = w3.eth.gas_price
            tx = contract.functions.recordSettlement(
                commitment,
                settlement_ref,
                approval_ref,
                instruction.project_reference,
                int(instruction.amount_millimes),
            ).build_transaction(
                {
                    "from": account.address,
                    "nonce": nonce,
                    "chainId": self.chain_id or int(w3.eth.chain_id),
                    "gasPrice": gas_price,
                }
            )
            tx["gas"] = int(w3.eth.estimate_gas(tx) * 1.25) + 1

            signed = w3.eth.account.sign_transaction(tx, self.private_key)
            raw_transaction = getattr(signed, "raw_transaction", None) or getattr(
                signed, "rawTransaction"
            )
            tx_hash = w3.eth.send_raw_transaction(raw_transaction)
            tx_hex = (
                tx_hash.to_0x_hex()
                if hasattr(tx_hash, "to_0x_hex")
                else Web3.to_hex(tx_hash)
            )
            receipt = w3.eth.wait_for_transaction_receipt(
                tx_hash, timeout=self.timeout_s
            )
        except ContractLogicError as exc:
            return self._failed(
                instruction,
                f"The contract rejected the settlement: {describe_contract_error(str(exc))}",
                **base,
            )
        except TimeExhausted as exc:
            return self._failed(
                instruction,
                f"Timed out waiting for the transaction receipt: {exc}",
                **base,
            )
        except (Web3Exception, ValueError, OSError) as exc:
            detail = describe_contract_error(str(exc))
            return self._failed(
                instruction,
                f"RPC/signing error: {type(exc).__name__}: {detail}",
                **base,
            )
        except Exception as exc:  # defensive: never fabricate a confirmation
            return self._failed(
                instruction,
                f"Unexpected settlement error: {type(exc).__name__}: {exc}",
                **base,
            )

        block_number = int(receipt.get("blockNumber", 0)) or None
        if int(receipt.get("status", 0)) != 1:
            return self._failed(
                instruction,
                "The transaction was mined with status 0 (reverted).",
                transaction_hash=tx_hex,
                block_number=block_number,
                **base,
            )

        try:
            events = contract.events.SettlementRecorded().process_receipt(receipt)
        except Exception as exc:
            return self._failed(
                instruction,
                f"Could not decode the SettlementRecorded event: {exc}",
                transaction_hash=tx_hex,
                block_number=block_number,
                **base,
            )
        matching = [
            event
            for event in events
            if bytes(event["args"]["commitmentHash"]) == commitment
        ]
        if not matching:
            return self._failed(
                instruction,
                "Receipt succeeded but the expected SettlementRecorded event is missing.",
                transaction_hash=tx_hex,
                block_number=block_number,
                **base,
            )

        return SettlementReceipt(
            status="CONFIRMED",
            commitment_hash=instruction.commitment_hash,
            transaction_hash=tx_hex,
            chain_id=int(w3.eth.chain_id),
            contract_address=Web3.to_checksum_address(self.contract_address),
            block_number=block_number,
            project_reference=instruction.project_reference,
            amount_millimes=instruction.amount_millimes,
            settlement_reference=instruction.settlement_reference,
            approval_reference=instruction.approval_reference,
            confirmed_at=utc_now_iso(),
            error="",
            provenance="blockchain",
            mocked=False,
        )

    # ------------------------------------------------------------------- reads
    def get_settlement(self, commitment_hash: str) -> dict[str, Any]:
        commitment = ensure_bytes32(commitment_hash, "commitment_hash")
        self.require_connected()
        result = self.contract.functions.getSettlement(
            Web3.to_bytes(hexstr=commitment)
        ).call()
        return {
            "commitment_hash": Web3.to_hex(result[0]),
            "settlement_reference": Web3.to_hex(result[1]),
            "approval_reference": Web3.to_hex(result[2]),
            "project_reference": result[3],
            "amount_millimes": int(result[4]),
            "recorded_at": int(result[5]),
            "recorded_by": result[6],
        }

    def is_settled(self, commitment_hash: str) -> bool:
        commitment = ensure_bytes32(commitment_hash, "commitment_hash")
        self.require_connected()
        return bool(
            self.contract.functions.isSettled(
                Web3.to_bytes(hexstr=commitment)
            ).call()
        )

    # ------------------------------------------------------------------ helper
    def _failed(
        self,
        instruction: SettlementInstruction,
        error: str,
        *,
        status: str = "FAILED",
        transaction_hash: str = "",
        block_number: int | None = None,
        **_: Any,
    ) -> SettlementReceipt:
        chain_id: int | None = self.chain_id or None
        if chain_id is None and self.is_connected():
            try:
                chain_id = int(self.w3.eth.chain_id)
            except Exception:
                chain_id = None
        contract_address = ""
        if self.contract_address and Web3.is_address(self.contract_address):
            contract_address = Web3.to_checksum_address(self.contract_address)
        return SettlementReceipt(
            status=status,
            commitment_hash=instruction.commitment_hash,
            transaction_hash=transaction_hash,
            chain_id=chain_id,
            contract_address=contract_address,
            block_number=block_number,
            project_reference=instruction.project_reference,
            amount_millimes=instruction.amount_millimes,
            settlement_reference=instruction.settlement_reference,
            approval_reference=instruction.approval_reference,
            confirmed_at=None,
            error=error,
            provenance="blockchain",
            mocked=False,
        )
