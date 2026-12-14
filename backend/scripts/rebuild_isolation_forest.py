"""Build a separately versioned training-only Isolation Forest artifact."""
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
from sklearn.ensemble import IsolationForest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.feature_engineering.anomaly_features import (
    ANOMALY_FEATURE_COLUMNS,
    build_anomaly_features,
)
from backend.app.feature_engineering.transaction_features import build_transaction_features


CUTOFF = pd.Timestamp("2017-06-07T00:00:00Z")
TRAIN_SEEDS = {11, 23, 37, 42}
VALIDATION_SEEDS = {51}
TEST_SEEDS = {73, 97}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def software_versions() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        "numpy": np.__version__,
        "pandas": pd.__version__,
        "scikit_learn": sklearn.__version__,
        "joblib": joblib.__version__,
    }


def require_no_split_overlap(tx: pd.DataFrame) -> None:
    roles = {
        role: set(tx.loc[tx["split_role"] == role, "simulation_seed"].astype(int).unique())
        for role in ("train", "validation", "test")
    }
    if roles["train"] != TRAIN_SEEDS:
        raise RuntimeError(f"Unexpected train seeds: {sorted(roles['train'])}")
    if roles["validation"] != VALIDATION_SEEDS:
        raise RuntimeError(f"Unexpected validation seeds: {sorted(roles['validation'])}")
    if roles["test"] != TEST_SEEDS:
        raise RuntimeError(f"Unexpected test seeds: {sorted(roles['test'])}")
    if set.intersection(*roles.values()):
        raise RuntimeError("Train, validation, and test seed sets overlap")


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
    transaction_ids_path = evidence / "03_sampling_ids" / "transaction_split_ids_v5_v7.csv"
    manifest_path = evidence / "02_source_data" / "multi_seed_dataset_manifest.json"
    checksum_path = evidence / "05_reproducibility_notes" / "SHA256SUMS.json"

    required = [
        accounts_path,
        transactions_path,
        transaction_ids_path,
        manifest_path,
        checksum_path,
    ]
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Missing recovered evidence: {missing}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest["context_end_utc"] != "2017-06-07T00:00:00Z":
        raise RuntimeError("Recovered context cutoff differs from the approved cutoff")

    accounts = pd.read_csv(accounts_path)
    tx = pd.read_csv(transactions_path)
    split_ids = pd.read_csv(
        transaction_ids_path,
        usecols=["transaction_id", "simulation_seed", "split_role", "prediction_period"],
    )

    if len(tx) != len(split_ids):
        raise RuntimeError("Transaction source and split ID row counts differ")
    require_no_split_overlap(split_ids)

    if set(tx["transaction_id"].astype(str)) != set(split_ids["transaction_id"].astype(str)):
        raise RuntimeError("Source transaction IDs do not match the split manifest")
    require_no_split_overlap(tx)

    transaction_features = build_transaction_features(tx, accounts, cutoff=CUTOFF)
    train_features = transaction_features.loc[
        transaction_features["simulation_seed"].astype(int).isin(TRAIN_SEEDS)
    ].copy()
    if train_features.empty:
        raise RuntimeError("No training feature rows were built")

    anomaly_features = build_anomaly_features(train_features)
    if anomaly_features.columns.tolist() != ANOMALY_FEATURE_COLUMNS:
        raise RuntimeError("Anomaly feature schema mismatch")
    if len(anomaly_features) != 341708:
        raise RuntimeError(
            f"Unexpected training feature count: {len(anomaly_features)}"
        )
    if not np.isfinite(anomaly_features.to_numpy(dtype=np.float32)).all():
        raise RuntimeError("Training anomaly features contain non-finite values")

    ids = train_features["transaction_id"].astype(str).reset_index(drop=True)
    seeds = train_features["simulation_seed"].astype(int).reset_index(drop=True)
    if ids.duplicated().any():
        raise RuntimeError("Duplicate training transaction IDs found")

    rng = np.random.default_rng(42)
    sample_positions = rng.choice(len(anomaly_features), size=60000, replace=False)
    sample_positions.sort()
    fit_features = anomaly_features.iloc[sample_positions].copy()
    fit_ids = ids.iloc[sample_positions].copy()
    fit_seeds = seeds.iloc[sample_positions].copy()

    model = IsolationForest(
        n_estimators=160,
        contamination=0.01,
        random_state=42,
        n_jobs=-1,
    )
    model.fit(fit_features)
    raw_scores = model.score_samples(fit_features)
    if not np.isfinite(raw_scores).all():
        raise RuntimeError("Isolation Forest produced non-finite reference scores")
    reference_scores = np.sort(raw_scores.astype(np.float32))

    args.output.mkdir(parents=True, exist_ok=True)
    artifact_path = args.output / "isolation_forest_rebuilt_v1.joblib"
    fit_ids_path = args.output / "fit_transaction_ids.csv"
    reference_path = args.output / "reference_scores_sorted.npy"
    registry_path = args.output / "rebuild_registry.json"

    artifact_bundle = {
        "description": "New training-seed-only Isolation Forest reconstruction. Not the historical V1 run.",
        "model": model,
        "feature_columns": ANOMALY_FEATURE_COLUMNS,
        "reference_scores_sorted": reference_scores,
        "rebuild_metadata": {
            "rebuild_version": "rebuilt_v1",
            "fit_row_count": 60000,
            "train_seeds": sorted(TRAIN_SEEDS),
            "validation_seeds": sorted(VALIDATION_SEEDS),
            "test_seeds": sorted(TEST_SEEDS),
            "context_cutoff": "2017-06-07T00:00:00Z",
            "sampling_method": "numpy.random.default_rng(42).choice(size=60000, replace=False)",
            "source_dataset_sha256": sha256(transactions_path),
            "source_accounts_sha256": sha256(accounts_path),
            "software_versions": software_versions(),
        },
    }
    joblib.dump(artifact_bundle, artifact_path)
    pd.DataFrame(
        {
            "transaction_id": fit_ids,
            "simulation_seed": fit_seeds,
            "split_role": "train",
        }
    ).to_csv(fit_ids_path, index=False)
    np.save(reference_path, reference_scores)

    normalization_dir = ROOT / "training_outputs" / "normalization"
    normalization_dir.mkdir(parents=True, exist_ok=True)
    normalizers_path = normalization_dir / "normalizers.json"

    try:
        existing_payload = json.loads(normalizers_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        existing_payload = None

    normalizers = (
        existing_payload["normalizers"]
        if isinstance(existing_payload, dict)
        and isinstance(existing_payload.get("normalizers"), dict)
        else {}
    )
    normalizers["isolation_forest"] = {
        "method": "empirical_percentile_rank",
        "model_id": "isolation_forest",
        "model_version": "rebuilt_v1",
        "reference_id": "isolation_forest_rebuilt_v1_training_60000",
        "reference_scores": [float(value) for value in reference_scores.tolist()],
        "reference_population_count": 60000,
        "training_seeds": sorted(TRAIN_SEEDS),
        "validation_seeds": sorted(VALIDATION_SEEDS),
        "test_seeds": sorted(TEST_SEEDS),
        "context_cutoff": "2017-06-07T00:00:00Z",
        "source_transaction_ids": str(fit_ids_path.relative_to(ROOT)),
        "source_transaction_dataset_sha256": sha256(transactions_path),
        "source_accounts_dataset_sha256": sha256(accounts_path),
    }

    payload = {
        "version": 1,
        "normalizers": normalizers,
        "provenance": {
            "status": "RECONSTRUCTED",
            "created_utc": datetime.now(timezone.utc).isoformat(),
            "historical_v1_reference_status": "UNVERIFIED",
            "rebuilt_if_artifact": str(artifact_path.relative_to(ROOT)),
            "software_versions": software_versions(),
        },
    }
    normalizers_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    artifact_hash = sha256(artifact_path)
    fit_ids_hash = sha256(fit_ids_path)
    reference_hash = sha256(reference_path)
    registry = {
        "rebuild_version": "rebuilt_v1",
        "status": "RECONSTRUCTED",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "artifact": str(artifact_path.relative_to(ROOT)),
        "artifact_sha256": artifact_hash,
        "fit_transaction_ids": str(fit_ids_path.relative_to(ROOT)),
        "fit_transaction_ids_sha256": fit_ids_hash,
        "reference_scores": str(reference_path.relative_to(ROOT)),
        "reference_scores_sha256": reference_hash,
        "reference_population_count": 60000,
        "feature_schema": ANOMALY_FEATURE_COLUMNS,
        "training_seeds": sorted(TRAIN_SEEDS),
        "validation_seeds": sorted(VALIDATION_SEEDS),
        "test_seeds": sorted(TEST_SEEDS),
        "context_cutoff": "2017-06-07T00:00:00Z",
        "source_transaction_dataset": str(transactions_path.relative_to(ROOT)),
        "source_transaction_dataset_sha256": sha256(transactions_path),
        "source_accounts_dataset": str(accounts_path.relative_to(ROOT)),
        "source_accounts_dataset_sha256": sha256(accounts_path),
        "model_config": {
            "n_estimators": 160,
            "contamination": 0.01,
            "random_state": 42,
            "n_jobs": -1,
        },
        "sampling_method": "numpy.random.default_rng(42).choice(size=60000, replace=False)",
        "historical_v1_reference_status": "UNVERIFIED",
        "software_versions": software_versions(),
    }
    registry_path.write_text(json.dumps(registry, indent=2), encoding="utf-8")

    print(json.dumps({
        "status": "RECONSTRUCTED",
        "artifact": str(artifact_path),
        "artifact_sha256": artifact_hash,
        "fit_rows": len(fit_ids),
        "fit_transaction_ids": str(fit_ids_path),
        "normalizers": str(normalizers_path),
        "registry": str(registry_path),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
