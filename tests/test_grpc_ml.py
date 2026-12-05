"""
Comprehensive Unit & Integration Test Suite for Student 2 Workstream:
- Protocol Buffers serialization & deserialization
- gRPC Unary & Client-Streaming RPCs + INVALID_ARGUMENT error handling
- Deterministic Public-Works Simulator reproducibility & 6 anomaly scenarios
- ML Feature Engineering, Rolling Z-Score, IsolationForest persistence & evaluation metrics
- Shared Section 7 Python integration adapter for Django & LangGraph
"""
from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

import grpc
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
GRPC_DIR = REPO_ROOT / "grpc_service"
for p in (str(REPO_ROOT), str(GRPC_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import tunisovereign_pb2
import tunisovereign_pb2_grpc
from backend.tunisovereign_core.ml_anomaly import (
    BaladiyaAnomalyDetector,
    FEATURE_COLUMNS,
    MODEL_VERSION,
    evaluate_inspection_event,
    evaluate_synthetic_dataset,
    extract_features_dataframe,
    validate_inspection_payload,
)
from grpc_service.client import dict_to_proto_request
from grpc_service.server import create_grpc_server
from simulator.tunisian_simulator import (
    ANOMALY_SCENARIOS,
    BaladiyaWorksSimulator,
    SimulatorConfig,
)


class BaladiyaGrpcAndMlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        train_sim = BaladiyaWorksSimulator(
            SimulatorConfig(seed=42, n_projects=8, milestones_per_project=3, inspections_per_milestone=8)
        )
        cls.train_events = train_sim.generate_events()
        cls.detector = BaladiyaAnomalyDetector(random_state=42).fit(cls.train_events)

    def test_01_protobuf_creation_and_serialization(self) -> None:
        req = tunisovereign_pb2.InspectionEventRequest(
            event_id="INS-0001",
            project_id=12,
            milestone_id=3,
            municipality_id=5,
            timestamp="2026-12-02T10:30:00Z",
            reported_progress_pct=42.0,
            expected_progress_pct=65.0,
            disbursed_amount=18000.0,
            completed_work_value=11500.0,
            latitude=35.167,
            longitude=8.836,
            location_is_simulated=True,
            evidence_reference="inspection/photo-0001.jpg",
            milestone_marked_completed=False,
        )
        raw_bytes = req.SerializeToString()
        self.assertGreater(len(raw_bytes), 0)

        decoded = tunisovereign_pb2.InspectionEventRequest()
        decoded.ParseFromString(raw_bytes)
        self.assertEqual(decoded.event_id, "INS-0001")
        self.assertEqual(decoded.project_id, 12)
        self.assertAlmostEqual(decoded.reported_progress_pct, 42.0)
        self.assertTrue(decoded.location_is_simulated)
        self.assertTrue(decoded.HasField("latitude"))
        self.assertAlmostEqual(decoded.latitude, 35.167)

    def test_02_grpc_unary_and_streaming_rpcs(self) -> None:
        server, port = create_grpc_server(port=0, detector=self.detector)
        server.start()
        try:
            with grpc.insecure_channel(f"localhost:{port}") as channel:
                stub = tunisovereign_pb2_grpc.PublicWorksInspectionServiceStub(channel)

                # Unary RPC check
                contract_event = {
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
                resp = stub.SubmitInspectionEvent(dict_to_proto_request(contract_event))
                self.assertEqual(resp.event_id, "INS-0001")
                self.assertTrue(resp.is_anomaly)
                self.assertIn("progress_gap_exceeds_threshold", resp.reasons)
                self.assertIn("disbursed_amount_exceeds_completed_work_value", resp.reasons)
                self.assertEqual(resp.model_version, MODEL_VERSION)

                # Client-Streaming RPC check
                stream_events = self.train_events[:24]
                summary = stub.StreamInspectionEvents(
                    dict_to_proto_request(ev) for ev in stream_events
                )
                self.assertEqual(summary.total_received, 24)
                self.assertEqual(len(summary.results), 24)
                self.assertGreaterEqual(summary.anomalies_detected, 1)
        finally:
            server.stop(0)

    def test_03_invalid_event_data_validation_and_grpc_error(self) -> None:
        bad_payload = {
            "event_id": "INS-BAD-1",
            "project_id": 1,
            "milestone_id": 1,
            "municipality_id": 1,
            "timestamp": "2026-12-02T10:30:00Z",
            "reported_progress_pct": 145.0,  # Invalid > 100%
            "expected_progress_pct": 60.0,
            "disbursed_amount": 5000.0,
            "completed_work_value": 5000.0,
        }
        with self.assertRaises(ValueError):
            validate_inspection_payload(bad_payload)

        server, port = create_grpc_server(port=0, detector=self.detector)
        server.start()
        try:
            with grpc.insecure_channel(f"localhost:{port}") as channel:
                stub = tunisovereign_pb2_grpc.PublicWorksInspectionServiceStub(channel)
                with self.assertRaises(grpc.RpcError) as ctx:
                    stub.SubmitInspectionEvent(dict_to_proto_request(bad_payload))
                self.assertEqual(ctx.exception.code(), grpc.StatusCode.INVALID_ARGUMENT)
        finally:
            server.stop(0)

    def test_04_simulator_reproducibility_and_simulated_coords(self) -> None:
        sim_a = BaladiyaWorksSimulator(SimulatorConfig(seed=77, n_projects=4, milestones_per_project=2, inspections_per_milestone=6))
        sim_b = BaladiyaWorksSimulator(SimulatorConfig(seed=77, n_projects=4, milestones_per_project=2, inspections_per_milestone=6))
        sim_c = BaladiyaWorksSimulator(SimulatorConfig(seed=88, n_projects=4, milestones_per_project=2, inspections_per_milestone=6))

        events_a = sim_a.generate_events()
        events_b = sim_b.generate_events()
        events_c = sim_c.generate_events()

        self.assertEqual(events_a, events_b)
        self.assertNotEqual(events_a, events_c)
        self.assertTrue(all(ev["location_is_simulated"] is True for ev in events_a))

    def test_05_normal_event_generation(self) -> None:
        normal_sim = BaladiyaWorksSimulator(
            SimulatorConfig(
                seed=42,
                n_projects=4,
                milestones_per_project=2,
                inspections_per_milestone=8,
                inject_anomalies=False,
            )
        )
        normal_events = normal_sim.generate_events()
        self.assertEqual(len(normal_events), 64)
        self.assertTrue(all(not ev["ground_truth_anomaly"] for ev in normal_events))
        self.assertTrue(all(ev["ground_truth_scenario"] == "normal" for ev in normal_events))

    def test_06_all_six_injected_anomaly_scenarios_detected(self) -> None:
        sim = BaladiyaWorksSimulator(
            SimulatorConfig(
                seed=42,
                n_projects=12,
                milestones_per_project=4,
                inspections_per_milestone=10,
                inject_anomalies=True,
                anomaly_rate=0.15,
            )
        )
        events = sim.generate_events()
        preds = self.detector.predict_batch(events)

        for scenario in ANOMALY_SCENARIOS:
            indices = [i for i, e in enumerate(events) if e["ground_truth_scenario"] == scenario]
            self.assertGreater(len(indices), 0, f"No events generated for scenario {scenario}")
            for idx in indices:
                self.assertTrue(
                    preds[idx]["is_anomaly"],
                    f"Failed to detect injected scenario {scenario} at {events[idx]['event_id']}",
                )
                self.assertIn(
                    scenario,
                    preds[idx]["reasons"],
                    f"Expected reason '{scenario}' in {preds[idx]['reasons']}",
                )

    def test_07_ml_preprocessing_and_rolling_zscore(self) -> None:
        df = extract_features_dataframe(self.train_events[:40], rolling_window=5)
        for col in FEATURE_COLUMNS + ["rolling_z_score"]:
            self.assertIn(col, df.columns)
            self.assertFalse(df[col].isna().any(), f"NaN values found in feature column {col}")
        self.assertTrue(np.isfinite(df[FEATURE_COLUMNS].to_numpy()).all())
        self.assertGreater(float(df["rolling_z_score"].max()), 0.0)

    def test_08_model_save_and_load_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            artifact = Path(tmpdir) / "test_iforest.joblib"
            self.detector.save(artifact)
            reloaded = BaladiyaAnomalyDetector.load(artifact)

            sample_batch = self.train_events[:15]
            orig_preds = self.detector.predict_batch(sample_batch)
            loaded_preds = reloaded.predict_batch(sample_batch)
            self.assertEqual(orig_preds, loaded_preds)

    def test_09_evaluation_metrics_harness(self) -> None:
        metrics = evaluate_synthetic_dataset(
            train_seed=42,
            eval_seed=104,
            n_projects=8,
            milestones_per_project=3,
            inspections_per_milestone=8,
        )
        self.assertGreaterEqual(metrics["precision"], 0.5)
        self.assertGreaterEqual(metrics["recall"], 0.9)
        self.assertGreaterEqual(metrics["f1_score"], 0.65)
        cm = metrics["confusion_matrix"]
        total_cm = cm["true_negatives"] + cm["false_positives"] + cm["false_negatives"] + cm["true_positives"]
        self.assertEqual(total_cm, metrics["eval_samples"])

    def test_10_python_integration_adapter_contract(self) -> None:
        contract_input = {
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
        result = evaluate_inspection_event(contract_input, detector=self.detector)
        expected_keys = {
            "event_id",
            "is_anomaly",
            "anomaly_score",
            "severity",
            "reasons",
            "model_version",
        }
        self.assertEqual(set(result.keys()), expected_keys)
        self.assertEqual(result["event_id"], "INS-0001")
        self.assertTrue(result["is_anomaly"])
        self.assertIsInstance(result["anomaly_score"], float)
        self.assertIn(result["severity"], {"LOW", "MEDIUM", "HIGH", "CRITICAL"})
        self.assertIsInstance(result["reasons"], list)


if __name__ == "__main__":
    unittest.main(verbosity=2)
