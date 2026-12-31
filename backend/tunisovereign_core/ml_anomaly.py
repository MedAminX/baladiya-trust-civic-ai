"""
Baladiya-Trust Machine Learning & Statistical Anomaly Detection Module
(DS2 Track 4: Public-Works Inspection Integrity)

Combines:
1. Unsupervised IsolationForest (Scikit-learn) over engineered domain features.
2. Rolling Z-Score statistical deviation analysis (Pandas / NumPy).
3. Configurable deterministic business-rule checks producing structured `reasons`.

IMPORTANT ARCHITECTURAL NOTE:
IsolationForest computes statistical isolation depth (an outlier score) and does
NOT provide causal explanations. Structured `reasons` returned by this module are
derived exclusively from deterministic business rules and rolling Z-score thresholds.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.metrics import confusion_matrix, f1_score, precision_score, recall_score
from sklearn.preprocessing import StandardScaler

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from simulator.tunisian_simulator import (
    BaladiyaWorksSimulator,
    DEFAULT_THRESHOLDS,
    SimulatorConfig,
)

MODEL_VERSION = "baladiya-anomaly-v1"

FEATURE_COLUMNS = [
    "progress_gap",
    "progress_ratio",
    "disbursement_excess",
    "disbursement_ratio",
    "progress_delta",
    "hours_since_prev",
    "progress_rate_per_day",
    "is_off_hours",
    "missing_evidence",
    "completed_without_trail",
    "rapid_duplicate_flag",
]


def validate_inspection_payload(event: dict[str, Any]) -> None:
    """Validate required fields and domain ranges of an inspection event."""
    required = [
        "event_id",
        "project_id",
        "milestone_id",
        "municipality_id",
        "timestamp",
        "reported_progress_pct",
        "expected_progress_pct",
        "disbursed_amount",
        "completed_work_value",
    ]
    for field_name in required:
        if field_name not in event or event[field_name] is None:
            raise ValueError(f"Missing required field: {field_name}")

    if not str(event["event_id"]).strip():
        raise ValueError("event_id must be a non-empty string")
    if int(event["project_id"]) <= 0 or int(event["milestone_id"]) <= 0 or int(event["municipality_id"]) <= 0:
        raise ValueError("project_id, milestone_id, and municipality_id must be positive integers")

    rep = float(event["reported_progress_pct"])
    exp = float(event["expected_progress_pct"])
    if not (0.0 <= rep <= 100.0) or not (0.0 <= exp <= 100.0):
        raise ValueError("Progress percentages must be within [0.0, 100.0]")

    disb = float(event["disbursed_amount"])
    work = float(event["completed_work_value"])
    if disb < 0.0 or work < 0.0:
        raise ValueError("disbursed_amount and completed_work_value must be non-negative")

    lat = event.get("latitude")
    lon = event.get("longitude")
    if lat is not None and not (-90.0 <= float(lat) <= 90.0):
        raise ValueError("latitude must be within [-90.0, 90.0]")
    if lon is not None and not (-180.0 <= float(lon) <= 180.0):
        raise ValueError("longitude must be within [-180.0, 180.0]")

    # Parse ISO timestamp to verify format
    ts_str = str(event["timestamp"]).replace("Z", "+00:00")
    pd.to_datetime(ts_str, utc=True)


def extract_features_dataframe(
    events: list[dict[str, Any]],
    rolling_window: int = 5,
) -> pd.DataFrame:
    """
    Transform raw inspection events into engineered tabular features + rolling Z-scores.
    """
    if not events:
        return pd.DataFrame(columns=FEATURE_COLUMNS + ["rolling_z_score"])

    df = pd.DataFrame(events).copy()
    df["parsed_ts"] = pd.to_datetime(df["timestamp"], utc=True)

    # Preserve original order index while sorting per project/milestone for temporal deltas
    df["_orig_idx"] = np.arange(len(df))
    df = df.sort_values(["project_id", "milestone_id", "parsed_ts", "_orig_idx"]).reset_index(drop=True)

    df["reported_progress_pct"] = df["reported_progress_pct"].astype(float)
    df["expected_progress_pct"] = df["expected_progress_pct"].astype(float)
    df["disbursed_amount"] = df["disbursed_amount"].astype(float)
    df["completed_work_value"] = df["completed_work_value"].astype(float)
    df["evidence_reference"] = df.get("evidence_reference", pd.Series([""] * len(df))).fillna("").astype(str)
    df["milestone_marked_completed"] = df.get(
        "milestone_marked_completed", df["reported_progress_pct"] >= 100.0
    ).fillna(False).astype(bool)

    # Core ratio and gap features
    df["progress_gap"] = df["expected_progress_pct"] - df["reported_progress_pct"]
    df["progress_ratio"] = df["reported_progress_pct"] / np.maximum(df["expected_progress_pct"], 1.0)
    df["disbursement_excess"] = df["disbursed_amount"] - df["completed_work_value"]
    df["disbursement_ratio"] = df["disbursed_amount"] / np.maximum(df["completed_work_value"], 1.0)

    # Temporal features grouped by (project_id, milestone_id)
    grp = df.groupby(["project_id", "milestone_id"], sort=False)
    prev_progress = grp["reported_progress_pct"].shift(1)
    prev_ts = grp["parsed_ts"].shift(1)

    df["progress_delta"] = (df["reported_progress_pct"] - prev_progress).fillna(
        df["reported_progress_pct"]
    )
    hours_diff = (df["parsed_ts"] - prev_ts).dt.total_seconds() / 3600.0
    df["hours_since_prev"] = hours_diff.fillna(48.0).clip(lower=0.01)

    days_diff = np.maximum(df["hours_since_prev"] / 24.0, 0.1)
    df["progress_rate_per_day"] = df["progress_delta"] / days_diff

    hour_of_day = df["parsed_ts"].dt.hour
    df["is_off_hours"] = ((hour_of_day >= 22) | (hour_of_day <= 5)).astype(float)
    df["missing_evidence"] = (df["evidence_reference"].str.strip() == "").astype(float)

    is_completed = df["milestone_marked_completed"] | (df["reported_progress_pct"] >= 100.0)
    df["completed_without_trail"] = (
        is_completed & ((df["progress_delta"] > 30.0) | (df["missing_evidence"] > 0.5))
    ).astype(float)

    df["rapid_duplicate_flag"] = (hours_diff.notna() & (hours_diff < 1.0)).astype(float)

    # Rolling Z-Score per project over key operational metrics
    z_scores = np.zeros(len(df), dtype=float)
    for col in ("progress_gap", "disbursement_ratio", "progress_rate_per_day"):
        roll_mean = df.groupby("project_id")[col].transform(
            lambda s: s.rolling(window=rolling_window, min_periods=2).mean()
        )
        roll_std = df.groupby("project_id")[col].transform(
            lambda s: s.rolling(window=rolling_window, min_periods=2).std(ddof=0)
        )
        col_z = np.where(
            (roll_std.notna()) & (roll_std > 1e-6),
            np.abs((df[col] - roll_mean) / roll_std),
            0.0,
        )
        z_scores = np.maximum(z_scores, col_z)

    df["rolling_z_score"] = np.round(z_scores, 4)

    # Restore original input order
    df = df.sort_values("_orig_idx").reset_index(drop=True)
    return df


class BaladiyaAnomalyDetector:
    """
    Hybrid Public-Works Anomaly Detector combining IsolationForest, Rolling Z-Score,
    and configurable deterministic business rules.
    """

    def __init__(
        self,
        contamination: float = 0.14,
        random_state: int = 42,
        thresholds: dict[str, float] | None = None,
        ml_score_threshold: float = 0.62,
        z_score_threshold: float = 2.2,
    ):
        self.contamination = contamination
        self.random_state = random_state
        self.thresholds = copy.deepcopy(thresholds or DEFAULT_THRESHOLDS)
        self.ml_score_threshold = ml_score_threshold
        self.z_score_threshold = z_score_threshold

        self.scaler = StandardScaler()
        self.model = IsolationForest(
            n_estimators=200,
            contamination=contamination,
            random_state=random_state,
        )
        self._score_min: float = -0.25
        self._score_max: float = 0.25
        self.is_fitted: bool = False

    def fit(self, events: list[dict[str, Any]]) -> "BaladiyaAnomalyDetector":
        """Fit scaler and IsolationForest on engineered public-works inspection features."""
        df = extract_features_dataframe(events)
        X = df[FEATURE_COLUMNS].to_numpy(dtype=float)
        X_scaled = self.scaler.fit_transform(X)
        self.model.fit(X_scaled)

        raw_scores = self.model.decision_function(X_scaled)
        self._score_min = float(np.percentile(raw_scores, 1))
        self._score_max = float(np.percentile(raw_scores, 99))
        if abs(self._score_max - self._score_min) < 1e-6:
            self._score_min -= 0.1
            self._score_max += 0.1
        self.is_fitted = True
        return self

    def _compute_ml_outlier_scores(self, X: np.ndarray) -> np.ndarray:
        """
        Convert IsolationForest decision_function (lower = more anomalous) into
        calibrated [0.0, 1.0] outlier scores (higher = more anomalous).
        """
        if not self.is_fitted:
            raise RuntimeError("BaladiyaAnomalyDetector must be fitted before scoring.")
        X_scaled = self.scaler.transform(X)
        raw_df = self.model.decision_function(X_scaled)
        norm = (self._score_max - raw_df) / (self._score_max - self._score_min)
        return np.clip(norm, 0.0, 1.0)

    def _evaluate_deterministic_reasons(
        self,
        row: pd.Series,
        seen_event_ids: set[str],
    ) -> list[str]:
        """
        Evaluate explicit, auditable business rules and statistical thresholds.
        Distinct from IsolationForest's unsupervised score.
        """
        reasons: list[str] = []
        th = self.thresholds

        if row["progress_gap"] > th["progress_gap_pct"]:
            reasons.append("progress_gap_exceeds_threshold")

        if row["disbursement_ratio"] > th["disbursement_ratio_max"] and row["disbursement_excess"] > 500.0:
            reasons.append("disbursed_amount_exceeds_completed_work_value")

        if row["completed_without_trail"] > 0.5:
            reasons.append("milestone_completed_without_inspection")

        ev_id = str(row.get("event_id", ""))
        is_dup_id = ev_id in seen_event_ids
        seen_event_ids.add(ev_id)

        if (
            is_dup_id
            or row["rapid_duplicate_flag"] > 0.5
            or row["progress_delta"] < th["progress_rollback_tolerance_pct"]
        ):
            reasons.append("duplicate_or_inconsistent_inspection")

        if row["progress_rate_per_day"] > th["max_daily_progress_pct"] and row["progress_delta"] > 15.0:
            reasons.append("implausible_progress_jump")

        if row["is_off_hours"] > 0.5:
            reasons.append("abnormal_temporal_inspection_pattern")

        if float(row["rolling_z_score"]) >= self.z_score_threshold:
            reasons.append("rolling_z_score_statistical_outlier")

        return reasons

    @staticmethod
    def _score_to_severity(score: float, is_anomaly: bool) -> str:
        if not is_anomaly:
            return "LOW"
        if score >= 0.88:
            return "CRITICAL"
        if score >= 0.72:
            return "HIGH"
        return "MEDIUM"

    def predict_batch(self, events: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Score and classify a batch/sequence of inspection events."""
        if not events:
            return []
        for ev in events:
            validate_inspection_payload(ev)

        df = extract_features_dataframe(events)
        X = df[FEATURE_COLUMNS].to_numpy(dtype=float)
        ml_scores = self._compute_ml_outlier_scores(X)

        seen_ids: set[str] = set()
        results: list[dict[str, Any]] = []

        for idx, row in df.iterrows():
            ml_score = float(ml_scores[idx])
            z_score = float(row["rolling_z_score"])
            z_norm = min(1.0, z_score / 4.0)

            reasons = self._evaluate_deterministic_reasons(row, seen_ids)
            rule_reasons = [r for r in reasons if r != "rolling_z_score_statistical_outlier"]

            # Combine unsupervised ML outlier score, rolling Z-score, and deterministic rule trigger
            rule_boost = 0.85 if rule_reasons else 0.0
            combined_score = round(
                float(min(1.0, max(rule_boost, 0.65 * ml_score + 0.35 * z_norm))),
                4,
            )

            is_anomaly = bool(
                len(rule_reasons) > 0
                or ml_score >= self.ml_score_threshold
                or z_score >= self.z_score_threshold
            )
            if is_anomaly and not reasons:
                reasons.append("isolation_forest_multivariate_outlier")

            severity = self._score_to_severity(combined_score, is_anomaly)

            results.append({
                "event_id": str(row["event_id"]),
                "is_anomaly": is_anomaly,
                "anomaly_score": combined_score,
                "severity": severity,
                "reasons": reasons,
                "model_version": MODEL_VERSION,
                "ml_isolation_score": round(ml_score, 4),
                "rolling_z_score": round(z_score, 4),
            })

        return results

    def predict_single(
        self,
        event: dict[str, Any],
        history: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Predict anomaly status for a single inspection event (with optional prior history)."""
        sequence = list(history or []) + [event]
        return self.predict_batch(sequence)[-1]

    def save(self, artifact_path: str | Path) -> Path:
        path = Path(artifact_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(
            {
                "contamination": self.contamination,
                "random_state": self.random_state,
                "thresholds": self.thresholds,
                "ml_score_threshold": self.ml_score_threshold,
                "z_score_threshold": self.z_score_threshold,
                "scaler": self.scaler,
                "model": self.model,
                "score_min": self._score_min,
                "score_max": self._score_max,
                "is_fitted": self.is_fitted,
            },
            path,
        )
        return path

    @classmethod
    def load(cls, artifact_path: str | Path) -> "BaladiyaAnomalyDetector":
        payload = joblib.load(artifact_path)
        det = cls(
            contamination=payload["contamination"],
            random_state=payload["random_state"],
            thresholds=payload["thresholds"],
            ml_score_threshold=payload["ml_score_threshold"],
            z_score_threshold=payload["z_score_threshold"],
        )
        det.scaler = payload["scaler"]
        det.model = payload["model"]
        det._score_min = payload["score_min"]
        det._score_max = payload["score_max"]
        det.is_fitted = payload["is_fitted"]
        return det


# ============================================================================
# Clean Python Integration Adapter for Django (Student 1) & LangGraph (Student 3)
# ============================================================================

_DEFAULT_MODEL_PATH = REPO_ROOT / "simulator" / "data" / "baladiya_iforest.joblib"
_CACHED_DETECTOR: BaladiyaAnomalyDetector | None = None


def get_default_detector(train_seed: int = 42) -> BaladiyaAnomalyDetector:
    """Load persisted model artifact or train deterministically on baseline data."""
    global _CACHED_DETECTOR
    if _CACHED_DETECTOR is not None:
        return _CACHED_DETECTOR

    if _DEFAULT_MODEL_PATH.exists():
        _CACHED_DETECTOR = BaladiyaAnomalyDetector.load(_DEFAULT_MODEL_PATH)
        return _CACHED_DETECTOR

    train_sim = BaladiyaWorksSimulator(
        SimulatorConfig(seed=train_seed, n_projects=12, milestones_per_project=4, inspections_per_milestone=10)
    )
    train_events = train_sim.generate_events()
    det = BaladiyaAnomalyDetector(random_state=train_seed).fit(train_events)
    det.save(_DEFAULT_MODEL_PATH)
    _CACHED_DETECTOR = det
    return det


def evaluate_inspection_event(
    event: dict[str, Any],
    history: list[dict[str, Any]] | None = None,
    detector: BaladiyaAnomalyDetector | None = None,
) -> dict[str, Any]:
    """
    Framework-agnostic Python adapter returning the exact Section 7 Anomaly Result contract:
    {
      "event_id": ...,
      "is_anomaly": ...,
      "anomaly_score": ...,
      "severity": ...,
      "reasons": [...],
      "model_version": "baladiya-anomaly-v1"
    }
    """
    det = detector or get_default_detector()
    raw = det.predict_single(event, history=history)
    return {
        "event_id": raw["event_id"],
        "is_anomaly": raw["is_anomaly"],
        "anomaly_score": raw["anomaly_score"],
        "severity": raw["severity"],
        "reasons": raw["reasons"],
        "model_version": raw["model_version"],
    }


def evaluate_synthetic_dataset(
    train_seed: int = 42,
    eval_seed: int = 104,
    n_projects: int = 12,
    milestones_per_project: int = 4,
    inspections_per_milestone: int = 10,
) -> dict[str, Any]:
    """
    Train on seed=train_seed and evaluate out-of-sample on an independent labelled
    synthetic dataset (seed=eval_seed), returning Precision, Recall, F1, and Confusion Matrix.
    """
    train_sim = BaladiyaWorksSimulator(
        SimulatorConfig(
            seed=train_seed,
            n_projects=n_projects,
            milestones_per_project=milestones_per_project,
            inspections_per_milestone=inspections_per_milestone,
        )
    )
    train_events = train_sim.generate_events()

    eval_sim = BaladiyaWorksSimulator(
        SimulatorConfig(
            seed=eval_seed,
            n_projects=n_projects,
            milestones_per_project=milestones_per_project,
            inspections_per_milestone=inspections_per_milestone,
        )
    )
    eval_events = eval_sim.generate_events()

    detector = BaladiyaAnomalyDetector(random_state=train_seed).fit(train_events)
    detector.save(_DEFAULT_MODEL_PATH)

    preds = detector.predict_batch(eval_events)
    y_true = np.array([1 if e["ground_truth_anomaly"] else 0 for e in eval_events], dtype=int)
    y_pred = np.array([1 if p["is_anomaly"] else 0 for p in preds], dtype=int)

    precision = round(float(precision_score(y_true, y_pred, zero_division=0)), 4)
    recall = round(float(recall_score(y_true, y_pred, zero_division=0)), 4)
    f1 = round(float(f1_score(y_true, y_pred, zero_division=0)), 4)
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()

    return {
        "model_version": MODEL_VERSION,
        "train_samples": len(train_events),
        "eval_samples": len(eval_events),
        "injected_anomalies": int(y_true.sum()),
        "predicted_anomalies": int(y_pred.sum()),
        "precision": precision,
        "recall": recall,
        "f1_score": f1,
        "confusion_matrix": {
            "true_negatives": int(tn),
            "false_positives": int(fp),
            "false_negatives": int(fn),
            "true_positives": int(tp),
        },
    }


if __name__ == "__main__":
    metrics = evaluate_synthetic_dataset()
    print("Baladiya-Trust ML Anomaly Evaluation Metrics:")
    print(json.dumps(metrics, indent=2))
