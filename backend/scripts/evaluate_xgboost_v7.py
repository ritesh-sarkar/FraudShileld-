"""Final held-out XGBoost V7 and comparison evaluation."""
from __future__ import annotations

import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
import xgboost as xgb
from sklearn.metrics import average_precision_score, confusion_matrix, f1_score, precision_score, recall_score, roc_auc_score

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.feature_engineering.transaction_features import (
    FEATURE_COLUMNS,
    build_transaction_features,
)


CUTOFF = pd.Timestamp("2017-06-07T00:00:00Z")
TEST_SEEDS = {73, 97}


def metrics(y_true: np.ndarray, scores: np.ndarray, threshold: float) -> dict:
    predicted = (scores >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y_true, predicted, labels=[0, 1]).ravel()
    return {
        "rows": int(len(y_true)),
        "positive_count": int(y_true.sum()),
        "threshold": float(threshold),
        "average_precision": float(average_precision_score(y_true, scores)),
        "roc_auc": float(roc_auc_score(y_true, scores)),
        "precision": float(precision_score(y_true, predicted, zero_division=0)),
        "recall": float(recall_score(y_true, predicted, zero_division=0)),
        "f1": float(f1_score(y_true, predicted, zero_division=0)),
        "false_positive_rate": float(fp / max(fp + tn, 1)),
        "confusion_matrix": {"labels": [0, 1], "matrix": [[int(tn), int(fp)], [int(fn), int(tp)]]},
        "tp": int(tp),
        "fp": int(fp),
        "tn": int(tn),
        "fn": int(fn),
    }


def per_seed(frame: pd.DataFrame, threshold: float) -> dict:
    result = {}
    for seed in sorted(TEST_SEEDS):
        subset = frame.loc[frame["simulation_seed"].astype(int) == seed]
        result[str(seed)] = metrics(
            subset["is_sar_transaction"].to_numpy(dtype=int),
            subset["score"].to_numpy(dtype=float),
            threshold,
        )
    return result


def main() -> int:
    evidence = ROOT / "FraudShield_Training_Evidence"
    accounts_path = evidence / "02_source_data" / "accounts_all_seeds.csv"
    transactions_path = evidence / "02_source_data" / "transactions_all_seeds.csv"
    accounts = pd.read_csv(accounts_path)
    tx = pd.read_csv(transactions_path)

    test_tx = tx.loc[tx["simulation_seed"].astype(int).isin(TEST_SEEDS)].copy()
    test_features = build_transaction_features(test_tx, accounts, cutoff=CUTOFF)
    test_features = test_features.merge(
        tx[["transaction_id", "is_sar_transaction"]],
        on="transaction_id",
        how="left",
        validate="one_to_one",
    )
    x_test = test_features[FEATURE_COLUMNS].replace([np.inf, -np.inf], np.nan).fillna(0)
    y_test = test_features["is_sar_transaction"].to_numpy(dtype=int)

    v7_registry = json.loads((ROOT / "artifacts" / "rebuilt_v2" / "xgboost_v7_registry.json").read_text(encoding="utf-8"))
    threshold = float(v7_registry["selected_threshold"])

    v7 = xgb.XGBClassifier()
    v7.load_model(ROOT / "artifacts" / "rebuilt_v2" / "xgboost_transaction_v7.json")
    v7_scores = v7.predict_proba(x_test)[:, 1]

    v1 = xgb.XGBClassifier()
    v1.load_model(ROOT / "artifacts" / "rebuilt_v1" / "xgboost_transaction_reconstructed_v6.json")
    v1_columns = json.loads((ROOT / "artifacts" / "rebuilt_v1" / "xgboost_feature_columns_reconstructed_v6.json").read_text(encoding="utf-8"))
    v1_scores = v1.predict_proba(test_features[v1_columns].replace([np.inf, -np.inf], np.nan).fillna(0))[:, 1]
    v1_threshold = 0.9930387139320374

    original_v6 = xgb.XGBClassifier()
    original_v6.load_model(ROOT / "artifacts" / "xgboost_transaction_v6.json")
    original_v6_columns = json.loads((ROOT / "artifacts" / "xgboost_feature_columns_v6.json").read_text(encoding="utf-8"))
    original_v6_scores = original_v6.predict_proba(test_features[original_v6_columns].replace([np.inf, -np.inf], np.nan).fillna(0))[:, 1]
    original_v6_threshold = 0.9930387139320374

    frame_v7 = test_features[["simulation_seed", "is_sar_transaction"]].copy()
    frame_v7["score"] = v7_scores
    frame_v1 = test_features[["simulation_seed", "is_sar_transaction"]].copy()
    frame_v1["score"] = v1_scores
    frame_original = test_features[["simulation_seed", "is_sar_transaction"]].copy()
    frame_original["score"] = original_v6_scores

    report = {
        "status": "TEST_SEEDS_EVALUATED",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "test_seeds": [73, 97],
        "combined_test_rows": int(len(test_features)),
        "test_positive_count": int(y_test.sum()),
        "test_seed_role": "final held-out evaluation only",
        "test_data_used_for_training": False,
        "test_data_used_for_threshold_selection": False,
        "test_data_used_for_hyperparameter_selection": False,
        "synthetic_label_caveat": "AMLSim SAR labels are synthetic AML/typology proxy labels, not real-world fraud ground truth.",
        "models": {
            "xgboost_v7_reconstructed": {
                "threshold": threshold,
                "combined": metrics(y_test, v7_scores, threshold),
                "per_seed": per_seed(frame_v7, threshold),
            },
            "reconstructed_v1": {
                "threshold": v1_threshold,
                "combined": metrics(y_test, v1_scores, v1_threshold),
                "per_seed": per_seed(frame_v1, v1_threshold),
            },
            "original_v6_allowlisted": {
                "threshold": original_v6_threshold,
                "historical_provenance_status": "PARTIAL",
                "combined": metrics(y_test, original_v6_scores, original_v6_threshold),
                "per_seed": per_seed(frame_original, original_v6_threshold),
            },
        },
        "software_versions": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "scikit_learn": sklearn.__version__,
            "xgboost": xgb.__version__,
        },
    }
    output = ROOT / "training_outputs" / "xgboost_v7" / "evaluation" / "held_out_test_results.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({
        "status": "TEST_SEEDS_EVALUATED",
        "output": str(output),
        "v7_threshold": threshold,
        "v7_combined_ap": report["models"]["xgboost_v7_reconstructed"]["combined"]["average_precision"],
        "v7_combined_roc_auc": report["models"]["xgboost_v7_reconstructed"]["combined"]["roc_auc"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
