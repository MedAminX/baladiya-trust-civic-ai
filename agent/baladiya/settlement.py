"""Settlement adapters.

Only Student 4's blockchain service may confirm a real transaction.  When no
service is configured the agent uses an explicitly **fixture** adapter whose
receipt is marked ``mocked=True`` and ``provenance="fixture"``.  It is never
presented as a real chain transaction.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Protocol

import httpx

from .config import Settings
from .contracts import BlockchainReceipt, DataProvenance, SettlementRequest, utc_now_iso

TX_HASH_PATTERN = re.compile(r"^0x[0-9a-fA-F]{64}$")


class SettlementSubmitError(RuntimeError):
    pass


class SettlementAdapter(Protocol):
    mode: str

    def submit(self, request: SettlementRequest) -> BlockchainReceipt: ...


class FixtureSettlementAdapter:
    """Deterministic local receipt, always labelled as mocked."""

    mode = "fixture"

    def submit(self, request: SettlementRequest) -> BlockchainReceipt:
        body = json.dumps(
            {
                "settlement_request_id": request.id,
                "commitment": request.commitment,
                "amount_tnd": request.amount_tnd,
                "domain": "baladiya-fixture-receipt-v1",
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        tx_hash = "0x" + hashlib.sha256(body.encode("utf-8")).hexdigest()
        return BlockchainReceipt(
            settlement_request_id=request.id,
            tx_hash=tx_hash,
            status="CONFIRMED",
            block_number=None,
            chain_id=None,
            contract_address="",
            provenance=DataProvenance.FIXTURE,
            mocked=True,
            confirmed_at=utc_now_iso(),
            error="",
        )


class HttpSettlementAdapter:
    """Calls Student 4's settlement endpoint and validates its receipt."""

    mode = "http"

    def __init__(self, url: str, timeout_s: float = 10.0) -> None:
        if not url:
            raise SettlementSubmitError("BALADIYA_SETTLEMENT_URL is required.")
        self.url = url
        self.timeout_s = timeout_s

    def submit(self, request: SettlementRequest) -> BlockchainReceipt:
        try:
            response = httpx.post(
                self.url,
                json=request.model_dump(mode="json"),
                timeout=self.timeout_s,
            )
            response.raise_for_status()
            payload: dict[str, Any] = response.json()
        except Exception as exc:  # network/JSON errors are returned as failures
            return BlockchainReceipt(
                settlement_request_id=request.id,
                tx_hash="",
                status="FAILED",
                provenance=DataProvenance.BLOCKCHAIN,
                mocked=False,
                error=f"Settlement service error: {type(exc).__name__}: {exc}",
            )

        tx_hash = str(payload.get("tx_hash", "")).strip()
        if not TX_HASH_PATTERN.match(tx_hash):
            return BlockchainReceipt(
                settlement_request_id=request.id,
                tx_hash=tx_hash,
                status="FAILED",
                provenance=DataProvenance.BLOCKCHAIN,
                mocked=False,
                error="The blockchain service returned an invalid tx_hash.",
            )
        status = str(payload.get("status", "")).upper()
        if status not in {"CONFIRMED", "FAILED", "PENDING"}:
            status = "FAILED"
        return BlockchainReceipt(
            settlement_request_id=request.id,
            tx_hash=tx_hash,
            status=status,  # type: ignore[arg-type]
            block_number=payload.get("block_number"),
            chain_id=payload.get("chain_id"),
            contract_address=str(payload.get("contract_address", "")),
            provenance=DataProvenance.BLOCKCHAIN,
            mocked=False,
            confirmed_at=payload.get("confirmed_at") or utc_now_iso(),
            error=str(payload.get("error", "")),
        )


def build_settlement_adapter(settings: Settings) -> SettlementAdapter:
    mode = settings.settlement_mode
    if mode == "http" or (mode == "auto" and settings.settlement_url):
        return HttpSettlementAdapter(
            settings.settlement_url, timeout_s=settings.settlement_timeout_s
        )
    return FixtureSettlementAdapter()


def submit_settlement(
    adapter: SettlementAdapter, request: SettlementRequest
) -> BlockchainReceipt:
    receipt = adapter.submit(request)
    if not isinstance(receipt, BlockchainReceipt):
        raise SettlementSubmitError("The settlement adapter returned an invalid receipt.")
    return receipt
