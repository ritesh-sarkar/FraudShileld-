"""Reconstruct a separately versioned XGBoost V6 artifact from recovered evidence."""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
import xgboost as xgb

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.feature_engineering.transaction_features import (
    FEATURE_COLUMNS,
    build_transaction_features,
)


TRAIN_SEEDS = {11, 23, 37, 42}
VALIDATION_SEEDS = {51}
TEST_SEEDS = {73, 97}
CUTOFF = pd.Timestamp("2017-06-07T00:00:00Z")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--evidence",
        type=Path,
        default=ROOT / "FraudShield_Training_Evidence",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "artifacts" / "rebuilt_v1",
    )
    args = parser.parse_args()

    evidence = args.evidence.resolve()
    accounts_path = evidence / "02_source_data" / "accounts_all_seeds.csv"
    transactions_path = evidence / "02_source_data" / "transactions_all_seeds.csv"
    split_ids_path = evidence / "03_sampling_ids" / "transaction_split_ids_v5_v7.csv"
    missing = [str(path) for path in (accounts_path, transactions_path, split_ids_path) if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Missing recovered evidence: {missing}")

    accounts = pd.read_csv(accounts_path)
    tx = pd.read_csv(transactions_path)
    split_ids = pd.read_csv(
        split_ids_path,
        usecols=["transaction_id", "simulation_seed", "split_role", "prediction_period", "is_sar_transaction"],
    )
    if len(tx) != len(split_ids):
        raise RuntimeError("Transaction source and split ID row counts differ")
    if set(tx["transaction_id"].astype(str)) != set(split_ids["transaction_id"].astype(str)):
        raise RuntimeError("Source transaction IDs do not match split IDs")

    role_seeds = {
        role: set(tx.loc[tx["split_role"] == role, "simulation_seed"].astype(int).unique())
        for role in ("train", "validation", "test")
    }
    if role_seeds["train"] != TRAIN_SEEDS:
        raise RuntimeError(f"Unexpected train seeds: {sorted(role_seeds['train'])}")
    if role_seeds["validation"] != VALIDATION_SEEDS:
        raise RuntimeError(f"Unexpected validation seeds: {sorted(role_seeds['validation'])}")
    if role_seeds["test"] != TEST_SEEDS:
        raise RuntimeError(f"Unexpected test seeds: {sorted(role_seeds['test'])}")
    if set.intersection(*role_seeds.values()):
        raise RuntimeError("Train, validation, and test seed sets overlap")

    tx_features = build_transaction_features(tx, accounts, cutoff=CUTOFF)
    labels = tx[["transaction_id", "is_sar_transaction"]].copy()
    labels["is_sar_transaction"] = labels["is_sar_transaction"].astype("int8")
    tx_features = tx_features.merge(
        labels,
        on="transaction_id",
        how="left",
        validate="one_to_one",
    )

    train = tx_features.loc[
        tx_features["simulation_seed"].astype(int).isin(TRAIN_SEEDS)
    ].copy()
    validation = tx_features.loc[
        tx_features["simulation_seed"].astype(int).isin(VALIDATION_SEEDS)
    ].copy()
    if len(train) != 341708 or len(validation) != 84081:
        raise RuntimeError(
            f"Unexpected train/validation post-context counts: {len(train)}/{len(validation)}"
        )
    if tx_features.loc[tx_features["simulation_seed"].astype(int).isin(TEST_SEEDS)].empty:
        raise RuntimeError("Test seed rows were unexpectedly absent")

    x_train = train[FEATURE_COLUMNS].replace([np.inf, -np.inf], np.nan).fillna(0)
    y_train = train["is_sar_transaction"].astype("int8")
    x_validation = validation[FEATURE_COLUMNS].replace([np.inf, -np.inf], np.nan).fillna(0)
    y_validation = validation["is_sar_transaction"].astype("int8")

    positive = int(y_train.sum())
    negative = int(len(y_train) - positive)
    scale_pos_weight = negative / max(positive, 1)

    model = xgb.XGBClassifier(
        n_estimators=450,
        max_depth=4,
        learning_rate=0.05,
        subsample=0.85,
        colsample_bytree=0.85,
        objective="binary:logistic",
        eval_metric="aucpr",
        scale_pos_weight=scale_pos_weight,
        n_jobs=-1,
        random_state=42,
        tree_method="hist",
    )
    model.fit(
        x_train,
        y_train,
        eval_set=[(x_validation, y_validation)],
        verbose=False,
    )

    train_scores = model.predict_proba(x_train)[:, 1].astype(np.float64)
    validation_scores = model.predict_proba(x_validation)[:, 1].astype(np.float64)
    if not np.isfinite(train_scores).all() or not np.isfinite(validation_scores).all():
        raise RuntimeError("XGBoost produced non-finite scores")

    from sklearn.metrics import precision_recall_curve

    precision, recall, thresholds = precision_recall_curve(y_validation, validation_scores)
    if len(thresholds) == 0:
        raise RuntimeError("Validation threshold selection produced no thresholds")
    f1 = 2 * precision[:-1] * recall[:-1] / (precision[:-1] + recall[:-1] + 1e-12)
    threshold = float(thresholds[int(np.argmax(f1))])

    args.output.mkdir(parents=True, exist_ok=True)
    model_path = args.output / "xgboost_transaction_reconstructed_v6.json"
    columns_path = args.output / "xgboost_feature_columns_reconstructed_v6.json"
    registry_path = args.output / "xgboost_reconstruction_registry.json"
    model.save_model(model_path)
    columns_path.write_text(json.dumps(FEATURE_COLUMNS, indent=2), encoding="utf-8")

    sorted_train_scores = np.sort(train_scores)
    reference_path = args.output / "xgboost_reconstructed_v6_training_scores.npy"
    np.save(reference_path, sorted_train_scores)

    created = datetime.now(timezone.utc).isoformat()
    registry = {
        "rebuild_version": "reconstructed_v6",
        "status": "RECONSTRUCTED",
        "created_utc": created,
        "artifact": str(model_path.relative_to(ROOT)),
        "artifact_sha256": sha256(model_path),
        "feature_columns": str(columns_path.relative_to(ROOT)),
        "feature_columns_sha256": sha256(columns_path),
        "reference_scores": str(reference_path.relative_to(ROOT)),
        "reference_scores_sha256": sha256(reference_path),
        "reference_population_count": len(sorted_train_scores),
        "training_seeds": sorted(TRAIN_SEEDS),
        "validation_seeds": sorted(VALIDATION_SEEDS),
        "test_seeds": sorted(TEST_SEEDS),
        "context_cutoff": "2017-06-07T00:00:00Z",
        "source_transaction_dataset_sha256": sha256(transactions_path),
        "source_accounts_dataset_sha256": sha256(accounts_path),
        "model_config": {
            "n_estimators": 450,
            "max_depth": 4,
            "learning_rate": 0.05,
            "subsample": 0.85,
            "colsample_bytree": 0.85,
            "objective": "binary:logistic",
            "eval_metric": "aucpr",
            "scale_pos_weight": scale_pos_weight,
            "random_state": 42,
            "tree_method": "hist",
        },
        "validation_threshold": {
            "method": "validation_seed_max_f1",
            "value": threshold,
            "validation_seed": 51,
        },
        "software_versions": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "scikit_learn": sklearn.__version__,
            "xgboost": xgb.__version__,
        },
        "provenance_note": "Reconstructed from the recovered V6 notebook configuration. It is not the historical packaged V6 artifact.",
    }
    registry_path.write_text(json.dumps(registry, indent=2), encoding="utf-8")

    normalization_dir = ROOT / "training_outputs" / "normalization"
    normalization_dir.mkdir(parents=True, exist_ok=True)
    normalizers_path = normalization_dir / "normalizers.json"
    try:
        payload = json.loads(normalizers_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        payload = {"version": 1, "normalizers": {}}
    normalizers = payload.setdefault("normalizers", {})
    normalizers["xgboost_transaction"] = {
        "method": "empirical_percentile_rank",
        "model_id": "xgboost_transaction",
        "model_version": "reconstructed_v6",
        "reference_id": "xgboost_transaction_reconstructed_v6_training",
        "reference_scores": [float(value) for value in sorted_train_scores.tolist()],
        "reference_population_count": len(sorted_train_scores),
        "training_seeds": sorted(TRAIN_SEEDS),
        "validation_seeds": sorted(VALIDATION_SEEDS),
        "test_seeds": sorted(TEST_SEEDS),
        "context_cutoff": "2017-06-07T00:00:00Z",
        "source_transaction_dataset_sha256": sha256(transactions_path),
    }
    payload["provenance"] = {
        "status": "PARTIAL_RECONSTRUCTION",
        "created_utc": created,
        "historical_normalizer_status": "UNVERIFIED",
        "rebuilt_xgboost_artifact": str(model_path.relative_to(ROOT)),
    }
    normalizers_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    print(json.dumps({
        "status": "RECONSTRUCTED",
        "artifact": str(model_path),
        "artifact_sha256": sha256(model_path),
        "train_rows": len(train),
        "validation_rows": len(validation),
        "validation_threshold": threshold,
        "registry": str(registry_path),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
