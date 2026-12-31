"""
Baladiya-Trust gRPC Public-Works Inspection & Anomaly Detection Server
(DS2 Track 4 — proto3 + grpcio)

Implements PublicWorksInspectionService defined in protos/tunisovereign.proto:
  - SubmitInspectionEvent (Unary RPC)
  - StreamInspectionEvents (Client-Streaming RPC)
"""
from __future__ import annotations

import argparse
from collections import defaultdict, deque
from concurrent import futures
import logging
from pathlib import Path
import sys
import threading
import time
from typing import Any

import grpc

REPO_ROOT = Path(__file__).resolve().parents[1]
GRPC_DIR = Path(__file__).resolve().parent
for p in (str(REPO_ROOT), str(GRPC_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import tunisovereign_pb2
import tunisovereign_pb2_grpc
from backend.tunisovereign_core.ml_anomaly import (
    BaladiyaAnomalyDetector,
    get_default_detector,
    validate_inspection_payload,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("baladiya.grpc.server")


def proto_request_to_dict(request: tunisovereign_pb2.InspectionEventRequest) -> dict[str, Any]:
    """Deserialize a protobuf InspectionEventRequest into a validated Python dict."""
    return {
        "event_id": request.event_id,
        "project_id": int(request.project_id),
        "milestone_id": int(request.milestone_id),
        "municipality_id": int(request.municipality_id),
        "timestamp": request.timestamp,
        "reported_progress_pct": float(request.reported_progress_pct),
        "expected_progress_pct": float(request.expected_progress_pct),
        "disbursed_amount": float(request.disbursed_amount),
        "completed_work_value": float(request.completed_work_value),
        "latitude": float(request.latitude) if request.HasField("latitude") else None,
        "longitude": float(request.longitude) if request.HasField("longitude") else None,
        "location_is_simulated": bool(request.location_is_simulated),
        "evidence_reference": request.evidence_reference,
        "milestone_marked_completed": bool(request.milestone_marked_completed),
    }


def dict_to_proto_response(result: dict[str, Any]) -> tunisovereign_pb2.AnomalyResultResponse:
    """Serialize an anomaly result dictionary into a protobuf AnomalyResultResponse."""
    return tunisovereign_pb2.AnomalyResultResponse(
        event_id=str(result["event_id"]),
        is_anomaly=bool(result["is_anomaly"]),
        anomaly_score=float(result["anomaly_score"]),
        severity=str(result["severity"]),
        reasons=[str(r) for r in result.get("reasons", [])],
        model_version=str(result["model_version"]),
        ml_isolation_score=float(result.get("ml_isolation_score", 0.0)),
        rolling_z_score=float(result.get("rolling_z_score", 0.0)),
    )


class PublicWorksInspectionServicer(tunisovereign_pb2_grpc.PublicWorksInspectionServiceServicer):
    """
    Contract-first gRPC servicer for public-works inspection events.
    Maintains bounded per-milestone rolling history for temporal delta & Z-score features.
    """

    def __init__(self, detector: BaladiyaAnomalyDetector | None = None, history_window: int = 25):
        self.detector = detector or get_default_detector()
        self.history_window = history_window
        self._history: dict[tuple[int, int], deque[dict[str, Any]]] = defaultdict(
            lambda: deque(maxlen=self.history_window)
        )
        self._lock = threading.Lock()

    def _score_event(self, event_dict: dict[str, Any]) -> dict[str, Any]:
        validate_inspection_payload(event_dict)
        key = (int(event_dict["project_id"]), int(event_dict["milestone_id"]))
        with self._lock:
            prior = list(self._history[key])
            result = self.detector.predict_single(event_dict, history=prior)
            self._history[key].append(event_dict)
        return result

    def SubmitInspectionEvent(
        self,
        request: tunisovereign_pb2.InspectionEventRequest,
        context: grpc.ServicerContext,
    ) -> tunisovereign_pb2.AnomalyResultResponse:
        try:
            event_dict = proto_request_to_dict(request)
            result = self._score_event(event_dict)
            logger.info(
                "Unary SubmitInspectionEvent event_id=%s project=%s is_anomaly=%s score=%.4f severity=%s",
                result["event_id"],
                event_dict["project_id"],
                result["is_anomaly"],
                result["anomaly_score"],
                result["severity"],
            )
            return dict_to_proto_response(result)
        except ValueError as exc:
            logger.warning("Invalid unary inspection payload: %s", exc)
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(exc))
        except Exception as exc:
            logger.exception("Internal error during SubmitInspectionEvent")
            context.abort(grpc.StatusCode.INTERNAL, f"Anomaly scoring failed: {exc}")

    def StreamInspectionEvents(
        self,
        request_iterator,
        context: grpc.ServicerContext,
    ) -> tunisovereign_pb2.InspectionBatchSummary:
        results: list[tunisovereign_pb2.AnomalyResultResponse] = []
        anomalies_count = 0

        try:
            for request in request_iterator:
                event_dict = proto_request_to_dict(request)
                res = self._score_event(event_dict)
                if res["is_anomaly"]:
                    anomalies_count += 1
                results.append(dict_to_proto_response(res))
        except ValueError as exc:
            logger.warning("Invalid streamed inspection payload: %s", exc)
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(exc))
        except Exception as exc:
            logger.exception("Internal error during StreamInspectionEvents")
            context.abort(grpc.StatusCode.INTERNAL, f"Stream scoring failed: {exc}")

        logger.info(
            "StreamInspectionEvents completed: received=%d anomalies=%d",
            len(results),
            anomalies_count,
        )
        return tunisovereign_pb2.InspectionBatchSummary(
            total_received=len(results),
            anomalies_detected=anomalies_count,
            results=results,
        )


def create_grpc_server(
    port: int = 50051,
    detector: BaladiyaAnomalyDetector | None = None,
    max_workers: int = 8,
) -> tuple[grpc.Server, int]:
    """Create and bind a gRPC server instance (use port=0 for ephemeral test port)."""
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=max_workers))
    servicer = PublicWorksInspectionServicer(detector=detector)
    tunisovereign_pb2_grpc.add_PublicWorksInspectionServiceServicer_to_server(servicer, server)
    bound_port = server.add_insecure_port(f"[::]:{port}")
    if bound_port == 0:
        raise RuntimeError(f"Failed to bind gRPC server to port {port}")
    return server, bound_port


def serve(port: int = 50051) -> None:
    server, bound_port = create_grpc_server(port=port)
    server.start()
    logger.info(
        "[Baladiya-Trust gRPC Server] Listening on port %d (proto3 binary transport)...",
        bound_port,
    )
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        logger.info("Shutting down gRPC server...")
        server.stop(0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Baladiya-Trust gRPC Server")
    parser.add_argument("--port", type=int, default=50051, help="TCP port to bind")
    args = parser.parse_args()
    serve(port=args.port)
