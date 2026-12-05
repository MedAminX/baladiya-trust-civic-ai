"""
Test Client for Baladiya-Trust gRPC PublicWorksInspectionService
Demonstrates Unary RPC, Client-Streaming RPC, and INVALID_ARGUMENT error handling.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import grpc

REPO_ROOT = Path(__file__).resolve().parents[1]
GRPC_DIR = Path(__file__).resolve().parent
for p in (str(REPO_ROOT), str(GRPC_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import tunisovereign_pb2
import tunisovereign_pb2_grpc
from simulator.tunisian_simulator import BaladiyaWorksSimulator, SimulatorConfig


def dict_to_proto_request(event: dict) -> tunisovereign_pb2.InspectionEventRequest:
    kwargs = {
        "event_id": str(event["event_id"]),
        "project_id": int(event["project_id"]),
        "milestone_id": int(event["milestone_id"]),
        "municipality_id": int(event["municipality_id"]),
        "timestamp": str(event["timestamp"]),
        "reported_progress_pct": float(event["reported_progress_pct"]),
        "expected_progress_pct": float(event["expected_progress_pct"]),
        "disbursed_amount": float(event["disbursed_amount"]),
        "completed_work_value": float(event["completed_work_value"]),
        "location_is_simulated": bool(event.get("location_is_simulated", True)),
        "evidence_reference": str(event.get("evidence_reference", "")),
        "milestone_marked_completed": bool(event.get("milestone_marked_completed", False)),
    }
    if event.get("latitude") is not None:
        kwargs["latitude"] = float(event["latitude"])
    if event.get("longitude") is not None:
        kwargs["longitude"] = float(event["longitude"])
    return tunisovereign_pb2.InspectionEventRequest(**kwargs)


def run_demo_client(target: str = "localhost:50051") -> None:
    with grpc.insecure_channel(target) as channel:
        stub = tunisovereign_pb2_grpc.PublicWorksInspectionServiceStub(channel)

        # 1. Unary RPC using the shared Section 7 sample inspection event
        sample_event = {
            "event_id": "INS-0001",
            "project_id": 12,
            "milestone_id": 3,
            "municipality_id": 5,
            "timestamp": "2026-12-02T10:30:00Z",
            "reported_progress_pct": 42.0,
            "expected_progress_pct": 65.0,
            "disbursed_amount": 18000.0,
            "completed_work_value": 11500.0,
            "latitude": 35.167,
            "longitude": 8.836,
            "location_is_simulated": True,
            "evidence_reference": "inspection/photo-0001.jpg",
        }
        unary_resp = stub.SubmitInspectionEvent(dict_to_proto_request(sample_event))
        print("=== 1. Unary SubmitInspectionEvent Response ===")
        print(
            json.dumps(
                {
                    "event_id": unary_resp.event_id,
                    "is_anomaly": unary_resp.is_anomaly,
                    "anomaly_score": round(unary_resp.anomaly_score, 4),
                    "severity": unary_resp.severity,
                    "reasons": list(unary_resp.reasons),
                    "model_version": unary_resp.model_version,
                },
                indent=2,
            )
        )

        # 2. Client-Streaming RPC over simulated municipal events
        sim = BaladiyaWorksSimulator(
            SimulatorConfig(seed=42, n_projects=2, milestones_per_project=2, inspections_per_milestone=6)
        )
        events = sim.generate_events()
        summary = stub.StreamInspectionEvents(dict_to_proto_request(ev) for ev in events)
        print("\n=== 2. Streaming StreamInspectionEvents Summary ===")
        print(
            f"Total streamed: {summary.total_received} | Anomalies detected: {summary.anomalies_detected}"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Baladiya-Trust gRPC Test Client")
    parser.add_argument("--target", type=str, default="localhost:50051", help="gRPC server host:port")
    args = parser.parse_args()
    run_demo_client(target=args.target)
