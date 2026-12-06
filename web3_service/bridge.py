"""Dependency-free HTTP bridge for the settlement service.

Student 3's ``HttpSettlementAdapter`` posts a ``SettlementRequest`` JSON object
to ``BALADIYA_SETTLEMENT_URL``. This module implements that endpoint with the
Python standard library only, so the blockchain workstream does not add a web
framework to the shared stack.

Endpoints
---------
``GET  /health``            RPC/contract health (no secrets).
``GET  /deployment``        Current deployment evidence (address, chain id).
``POST /settle``            Submit one approved settlement.
``GET  /settlements/<hash>`` Read one anchored settlement.

Run with::

    python -m web3_service.bridge --host 127.0.0.1 --port 8090
"""

from __future__ import annotations

import argparse
import json
import logging
import os
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse

from .deploy import load_latest_deployment
from .models import SettlementValidationError, instruction_from_agent_payload
from .service import SettlementService, service_from_env

LOGGER = logging.getLogger("web3_service.bridge")
MAX_BODY_BYTES = 64 * 1024
TOKEN_ENV = "BALADIYA_SETTLEMENT_TOKEN"


def _json_default(value: Any) -> Any:
    if hasattr(value, "to_dict"):
        return value.to_dict()
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _receipt_payload(receipt: Any, settlement_request_id: int | str | None) -> dict[str, Any]:
    payload = receipt.to_dict()
    if settlement_request_id is not None:
        try:
            payload["settlement_request_id"] = int(settlement_request_id)
        except (TypeError, ValueError):
            payload["settlement_request_id"] = settlement_request_id
        payload.update(receipt.to_agent_receipt(settlement_request_id))
    return payload


class SettlementRequestHandler(BaseHTTPRequestHandler):
    service: SettlementService
    server_version = "BaladiyaSettlement/1.0"

    # ------------------------------------------------------------------ helpers
    def _send_json(
        self,
        status: int,
        payload: dict[str, Any] | list[Any],
        *,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        body = json.dumps(payload, default=_json_default, ensure_ascii=False).encode(
            "utf-8"
        )
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        expected = os.getenv(TOKEN_ENV, "").strip()
        if not expected:
            return True
        supplied = self.headers.get("Authorization", "")
        if supplied.lower().startswith("bearer "):
            supplied = supplied[7:].strip()
        else:
            supplied = self.headers.get("X-Settlement-Token", "").strip()
        return supplied == expected

    def _read_json_body(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError as exc:
            raise SettlementValidationError("Invalid Content-Length header.") from exc
        if length <= 0:
            raise SettlementValidationError("A JSON request body is required.")
        if length > MAX_BODY_BYTES:
            raise SettlementValidationError(
                f"Request body exceeds the {MAX_BODY_BYTES} byte limit."
            )
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SettlementValidationError("The request body is not valid JSON.") from exc
        if not isinstance(payload, dict):
            raise SettlementValidationError("The JSON body must be an object.")
        return payload

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        LOGGER.info("%s - %s", self.address_string(), format % args)

    # ------------------------------------------------------------------- routes
    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path.rstrip("/") or "/"
        if path in {"/", "/health"}:
            self._send_json(HTTPStatus.OK, self.service.health())
            return
        if path == "/deployment":
            deployment = load_latest_deployment()
            if deployment is None:
                self._send_json(
                    HTTPStatus.NOT_FOUND,
                    {"status": "error", "error": "No deployment evidence found."},
                )
                return
            self._send_json(HTTPStatus.OK, deployment)
            return
        if path.startswith("/settlements/"):
            commitment = path.rsplit("/", 1)[-1]
            try:
                payload = self.service.client.get_settlement(commitment)  # type: ignore[attr-defined]
            except Exception as exc:
                self._send_json(
                    HTTPStatus.NOT_FOUND,
                    {"status": "error", "error": f"{type(exc).__name__}: {exc}"},
                )
                return
            self._send_json(HTTPStatus.OK, payload)
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"status": "error", "error": "Not found."})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path.rstrip("/") or "/"
        if path != "/settle":
            self._send_json(
                HTTPStatus.NOT_FOUND, {"status": "error", "error": "Not found."}
            )
            return
        if not self._authorized():
            self._send_json(
                HTTPStatus.UNAUTHORIZED,
                {"status": "error", "error": "Missing or invalid settlement token."},
            )
            return
        try:
            payload = self._read_json_body()
        except SettlementValidationError as exc:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"status": "error", "error": str(exc)},
            )
            return

        # Validate before handing anything to the chain adapter; this keeps
        # malformed requests from ever reaching a signing key.
        try:
            instruction_from_agent_payload(payload)
        except SettlementValidationError as exc:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"status": "error", "error": f"Rejected settlement request: {exc}"},
            )
            return

        receipt = self.service.settle(payload)
        # The request was valid and processed: return HTTP 200 even when the
        # settlement itself failed, so Student 3 receives the structured
        # status/error instead of a generic transport exception.
        self._send_json(HTTPStatus.OK, _receipt_payload(receipt, payload.get("id")))

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Allow", "GET, POST, OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()


def build_server(
    host: str = "127.0.0.1",
    port: int = 8090,
    service: SettlementService | None = None,
) -> ThreadingHTTPServer:
    handler = type(
        "BoundSettlementRequestHandler",
        (SettlementRequestHandler,),
        {"service": service or service_from_env()},
    )
    return ThreadingHTTPServer((host, port), handler)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Baladiya settlement HTTP bridge.")
    parser.add_argument("--host", default=os.getenv("BALADIYA_SETTLEMENT_HOST", "127.0.0.1"))
    parser.add_argument(
        "--port", type=int, default=int(os.getenv("BALADIYA_SETTLEMENT_PORT", "8090"))
    )
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    server = build_server(args.host, args.port)
    LOGGER.info("Settlement bridge listening on http://%s:%s", args.host, args.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        LOGGER.info("Shutting down.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
