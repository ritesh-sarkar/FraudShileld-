"""Reconstruct a separately versioned Extra Trees account artifact."""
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
from sklearn.ensemble import ExtraTreesClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import precision_recall_curve

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.feature_engineering.account_features import build_account_context_features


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


def choose_threshold(y_true: np.ndarray, scores: np.ndarray) -> float:
    precision, recall, thresholds = precision_recall_curve(y_true, scores)
    if len(thresholds) == 0:
        raise RuntimeError("Validation threshold selection produced no thresholds")
    f1 = 2 * precision[:-1] * recall[:-1] / (precision[:-1] + recall[:-1] + 1e-12)
    return float(thresholds[int(np.argmax(f1))])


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
    missing = [str(path) for path in (accounts_path, transactions_path) if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Missing recovered evidence: {missing}")

    accounts = pd.read_csv(accounts_path)
    tx = pd.read_csv(
        transactions_path,
        usecols=[
            "sender_account_id",
            "receiver_account_id",
            "amount",
            "timestamp",
            "simulation_seed",
            "split_role",
        ],
    )
    role_seeds = {
        role: set(accounts.loc[accounts["split_role"] == role, "simulation_seed"].astype(int).unique())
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

    authorized_tx = tx.loc[
        tx["simulation_seed"].astype(int).isin(TRAIN_SEEDS | VALIDATION_SEEDS)
    ].copy()
    features = build_account_context_features(
        accounts,
        authorized_tx,
        cutoff=CUTOFF,
    )
    train_ids = set(accounts.loc[accounts["simulation_seed"].astype(int).isin(TRAIN_SEEDS), "account_id"].astype(str))
    validation_ids = set(accounts.loc[accounts["simulation_seed"].astype(int).isin(VALIDATION_SEEDS), "account_id"].astype(str))
    train_features = features.loc[features.index.astype(str).isin(train_ids)].copy()
    validation_features = features.loc[features.index.astype(str).isin(validation_ids)].copy()
    if len(train_features) != 5784 or len(validation_features) != 1446:
        raise RuntimeError(
            f"Unexpected account feature counts: {len(train_features)}/{len(validation_features)}"
        )

    train_labels = accounts.set_index("account_id").loc[train_features.index.astype(str), "is_sar_member"].astype("int8").to_numpy()
    validation_labels = accounts.set_index("account_id").loc[validation_features.index.astype(str), "is_sar_member"].astype("int8").to_numpy()

    imputer = SimpleImputer(strategy="median")
    x_train = imputer.fit_transform(train_features)
    x_validation = imputer.transform(validation_features)
    model = ExtraTreesClassifier(
        n_estimators=400,
        max_features="sqrt",
        min_samples_leaf=2,
        class_weight="balanced",
        n_jobs=-1,
        random_state=42,
    )
    model.fit(x_train, train_labels)
    train_scores = model.predict_proba(x_train)[:, 1].astype(np.float64)
    validation_scores = model.predict_proba(x_validation)[:, 1].astype(np.float64)
    if not np.isfinite(train_scores).all() or not np.isfinite(validation_scores).all():
        raise RuntimeError("Extra Trees produced non-finite scores")
    threshold = choose_threshold(validation_labels, validation_scores)

    args.output.mkdir(parents=True, exist_ok=True)
    artifact_path = args.output / "extra_trees_account_reconstructed_v5.joblib"
    registry_path = args.output / "extra_trees_reconstruction_registry.json"
    reference_path = args.output / "extra_trees_reconstructed_v5_training_scores.npy"

    joblib.dump({
        "description": "New training-seed-only Extra Trees reconstruction. Not the historical V5 artifact.",
        "imputer": imputer,
        "model": model,
        "feature_columns": train_features.columns.tolist(),
        "threshold": threshold,
        "rebuild_metadata": {
            "rebuild_version": "reconstructed_v5",
            "train_seeds": sorted(TRAIN_SEEDS),
            "validation_seeds": sorted(VALIDATION_SEEDS),
            "test_seeds": sorted(TEST_SEEDS),
            "context_cutoff": "2017-06-07T00:00:00Z",
        },
    }, artifact_path)
    sorted_scores = np.sort(train_scores)
    np.save(reference_path, sorted_scores)

    created = datetime.now(timezone.utc).isoformat()
    registry = {
        "rebuild_version": "reconstructed_v5",
        "status": "RECONSTRUCTED",
        "created_utc": created,
        "artifact": str(artifact_path.relative_to(ROOT)),
        "artifact_sha256": sha256(artifact_path),
        "reference_scores": str(reference_path.relative_to(ROOT)),
        "reference_scores_sha256": sha256(reference_path),
        "reference_population_count": len(sorted_scores),
        "feature_columns": train_features.columns.tolist(),
        "feature_column_count": len(train_features.columns),
        "training_seeds": sorted(TRAIN_SEEDS),
        "validation_seeds": sorted(VALIDATION_SEEDS),
        "test_seeds": sorted(TEST_SEEDS),
        "context_cutoff": "2017-06-07T00:00:00Z",
        "source_accounts_dataset_sha256": sha256(accounts_path),
        "source_transaction_dataset_sha256": sha256(transactions_path),
        "model_config": {
            "n_estimators": 400,
            "max_features": "sqrt",
            "min_samples_leaf": 2,
            "class_weight": "balanced",
            "n_jobs": -1,
            "random_state": 42,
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
            "scikit_learn": __import__("sklearn").__version__,
            "joblib": joblib.__version__,
        },
    }
    registry_path.write_text(json.dumps(registry, indent=2), encoding="utf-8")

    normalizers_path = ROOT / "training_outputs" / "normalization" / "normalizers.json"
    try:
        payload = json.loads(normalizers_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        payload = {"version": 1, "normalizers": {}}
    normalizers = payload.setdefault("normalizers", {})
    normalizers["extra_trees_account"] = {
        "method": "empirical_percentile_rank",
        "model_id": "extra_trees_account",
        "model_version": "reconstructed_v5",
        "reference_id": "extra_trees_account_reconstructed_v5_training",
        "reference_scores": [float(value) for value in sorted_scores.tolist()],
        "reference_population_count": len(sorted_scores),
        "training_seeds": sorted(TRAIN_SEEDS),
        "validation_seeds": sorted(VALIDATION_SEEDS),
        "test_seeds": sorted(TEST_SEEDS),
        "context_cutoff": "2017-06-07T00:00:00Z",
        "source_accounts_dataset_sha256": sha256(accounts_path),
    }
    payload["provenance"] = {
        "status": "PARTIAL_RECONSTRUCTION",
        "created_utc": created,
        "rebuilt_extra_trees_artifact": str(artifact_path.relative_to(ROOT)),
    }
    normalizers_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    print(json.dumps({
        "status": "RECONSTRUCTED",
        "artifact": str(artifact_path),
        "artifact_sha256": sha256(artifact_path),
        "train_rows": len(train_features),
        "validation_rows": len(validation_features),
        "validation_threshold": threshold,
        "registry": str(registry_path),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
