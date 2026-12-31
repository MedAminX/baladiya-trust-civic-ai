
# Baladiya-Trust (Track 4) — gRPC Service, Simulator & ML Anomaly Engine



## 1. Exact Run Commands



### Compile Protocol Buffers (`proto3`) into Python gRPC Stubs

```powershell

python -m grpc_tools.protoc -I./protos --python_out=./grpc_service --grpc_python_out=./grpc_service ./protos/tunisovereign.proto

```



### Run Deterministic Public-Works Simulator (Exports JSON & CSV)

```powershell

python simulator/tunisian_simulator.py --seed 42 --projects 12 --milestones 4 --steps 10

```



### Train & Evaluate ML Anomaly Detector (IsolationForest + Rolling Z-Score)

```powershell

python backend/tunisovereign_core/ml_anomaly.py

```



### Start gRPC Server & Run Demo Client

```powershell

# Terminal 1

python grpc_service/server.py --port 50051



# Terminal 2

python grpc_service/client.py --target localhost:50051

```



### Execute Unit & Integration Tests

```powershell

python -m unittest discover -s tests -p "test_grpc_ml.py" -v

```



## 2. Configurable Thresholds & Business Rules (`DEFAULT_THRESHOLDS`)

| Threshold Key | Default | Meaning & Operational Trigger |

| :--- | :--- | :--- |

| `progress_gap_pct` | `20.0` | Flags `progress_gap_exceeds_threshold` when `expected_progress_pct - reported_progress_pct > 20%` (aligned with DS2 Track 4 spec). |

| `disbursement_ratio_max` | `1.30` | Flags `disbursed_amount_exceeds_completed_work_value` when disbursed funds exceed verified completed work value by >30% (and >500 TND). |

| `max_daily_progress_pct` | `12.0` | Flags `implausible_progress_jump` when cumulative progress rises faster than 12%/day with a >15% single-step jump. |

| `progress_rollback_tolerance_pct` | `-2.0` | Flags `duplicate_or_inconsistent_inspection` when cumulative progress drops below prior inspection beyond minor noise, or when duplicate timestamps (<1h) occur. |

| `off_hours_start` / `off_hours_end` | `22.0` / `5.0` | Flags `abnormal_temporal_inspection_pattern` for nocturnal audit submissions outside 06:00–21:59 UTC. |

| `z_score_threshold` | `2.2` | Flags `rolling_z_score_statistical_outlier` when a project's rolling 5-event Z-score on progress gap, disbursement ratio, or velocity exceeds 2.2 standard deviations. |



## 3. ML Methodology, Evaluation & Limitations

- **Synthetic Label Generation:** `BaladiyaWorksSimulator` generates baseline normal municipal inspection sequences across 7 Tunisian municipalities (`location_is_simulated=True`) and deterministically injects 6 balanced anomaly classes (`15%` anomaly rate) on independent evaluation seeds (`train_seed=42`, `eval_seed=104`).

- **Engineered Features (11 Features + Rolling Z-Score):** `progress_gap`, `progress_ratio`, `disbursement_excess`, `disbursement_ratio`, `progress_delta`, `hours_since_prev`, `progress_rate_per_day`, `is_off_hours`, `missing_evidence`, `completed_without_trail`, and `rapid_duplicate_flag`.

- **Explainability Separation:** `IsolationForest` produces an unsupervised outlier score (`ml_isolation_score`) and does **not** imply causality; structured `reasons` are generated strictly by deterministic rules and rolling Z-score thresholds.

- **Limitations & Error Trade-offs:** Synthetic sequences approximate real municipal workflows with stationary noise distributions. In public-works oversight, **false negatives** risk undetected fund diversion or stalled infrastructure, whereas **false positives** trigger additional human auditor reviews (mitigated by Track 4's `HumanApproval` gate).



## 4. Python Integration Adapter for Django (Student 1) & LangGraph (Student 3)

```python

from backend.tunisovereign_core.ml_anomaly import evaluate_inspection_event



result = evaluate_inspection_event(event_dict, history=prior_milestone_events)

# Returns exact Section 7 contract:

# {"event_id": ..., "is_anomaly": ..., "anomaly_score": ..., "severity": ..., "reasons": [...], "model_version": "baladiya-anomaly-v1"}

```

