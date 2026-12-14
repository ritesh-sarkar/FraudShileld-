"""Controlled validation-selected XGBoost V7 reconstruction."""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
import xgboost as xgb
from sklearn.metrics import (
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_recall_curve,
    precision_score,
    recall_score,
    roc_auc_score,
)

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

CANDIDATES = [
    {"experiment_id": "A_notebook_v6", "max_depth": 4, "learning_rate": 0.05, "n_estimators": 450, "min_child_weight": 5, "subsample": 0.85, "colsample_bytree": 0.85, "gamma": 0.0, "reg_alpha": 0.1, "reg_lambda": 5.0},
    {"experiment_id": "B_provenance_v6", "max_depth": 6, "learning_rate": 0.3, "n_estimators": 450, "min_child_weight": 5, "subsample": 0.85, "colsample_bytree": 0.85, "gamma": 0.0, "reg_alpha": 0.1, "reg_lambda": 5.0},
    {"experiment_id": "C_depth4_lr03", "max_depth": 4, "learning_rate": 0.03, "n_estimators": 600, "min_child_weight": 3, "subsample": 0.85, "colsample_bytree": 0.85, "gamma": 0.1, "reg_alpha": 0.01, "reg_lambda": 2.0},
    {"experiment_id": "D_depth4_lr05", "max_depth": 4, "learning_rate": 0.05, "n_estimators": 600, "min_child_weight": 3, "subsample": 0.9, "colsample_bytree": 0.9, "gamma": 0.1, "reg_alpha": 0.01, "reg_lambda": 2.0},
    {"experiment_id": "E_depth5_lr05", "max_depth": 5, "learning_rate": 0.05, "n_estimators": 600, "min_child_weight": 3, "subsample": 0.9, "colsample_bytree": 0.9, "gamma": 0.1, "reg_alpha": 0.01, "reg_lambda": 2.0},
    {"experiment_id": "F_depth6_lr10", "max_depth": 6, "learning_rate": 0.1, "n_estimators": 600, "min_child_weight": 3, "subsample": 0.9, "colsample_bytree": 0.9, "gamma": 0.1, "reg_alpha": 0.01, "reg_lambda": 2.0},
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def threshold_for_policy(y_true: np.ndarray, scores: np.ndarray) -> dict:
    precision, recall, thresholds = precision_recall_curve(y_true, scores)
    if len(thresholds) == 0:
        raise RuntimeError("Validation produced no PR thresholds")
    precision = precision[:-1]
    recall = recall[:-1]
    fpr = None
    from sklearn.metrics import roc_curve
    fpr_values, _, _ = roc_curve(y_true, scores)
    rows = []
    for i, threshold in enumerate(thresholds):
        predicted = (scores >= threshold).astype(int)
        tn, fp, fn, tp = confusion_matrix(y_true, predicted, labels=[0, 1]).ravel()
        fpr_now = fp / max(fp + tn, 1)
        rows.append({
            "threshold": float(threshold),
            "precision": float(precision[i]),
            "recall": float(recall[i]),
            "false_positive_rate": float(fpr_now),
            "tp": int(tp),
            "fp": int(fp),
            "tn": int(tn),
            "fn": int(fn),
        })
    eligible = [row for row in rows if row["recall"] >= 0.25 and row["false_positive_rate"] <= 0.01]
    if not eligible:
        eligible = [row for row in rows if row["recall"] >= 0.20]
    if not eligible:
        eligible = rows
    selected = sorted(
        eligible,
        key=lambda row: (row["precision"], row["false_positive_rate"] * -1, row["recall"]),
        reverse=True,
    )[0]
    return selected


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
        "confusion_matrix": {
            "labels": [0, 1],
            "matrix": [[int(tn), int(fp)], [int(fn), int(tp)]],
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence", type=Path, default=ROOT / "FraudShield_Training_Evidence")
    parser.add_argument("--output", type=Path, default=ROOT / "training_outputs" / "xgboost_v7")
    parser.add_argument("--candidate-limit", type=int, default=6)
    args = parser.parse_args()

    evidence = args.evidence.resolve()
    accounts_path = evidence / "02_source_data" / "accounts_all_seeds.csv"
    transactions_path = evidence / "02_source_data" / "transactions_all_seeds.csv"
    split_ids_path = evidence / "03_sampling_ids" / "transaction_split_ids_v5_v7.csv"
    missing = [str(path) for path in (accounts_path, transactions_path, split_ids_path) if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Missing evidence: {missing}")

    accounts = pd.read_csv(accounts_path)
    tx = pd.read_csv(transactions_path)
    split_ids = pd.read_csv(
        split_ids_path,
        usecols=["transaction_id", "simulation_seed", "split_role", "prediction_period", "is_sar_transaction"],
    )
    if len(tx) != len(split_ids):
        raise RuntimeError("Transaction source and split ID counts differ")
    if set(tx["transaction_id"].astype(str)) != set(split_ids["transaction_id"].astype(str)):
        raise RuntimeError("Source transaction IDs do not match split manifest")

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

    # Lock test seeds out of feature construction and all experiment work.
    experiment_tx = tx.loc[
        tx["simulation_seed"].astype(int).isin(TRAIN_SEEDS | VALIDATION_SEEDS)
    ].copy()
    features = build_transaction_features(experiment_tx, accounts, cutoff=CUTOFF)
    labels = tx[["transaction_id", "is_sar_transaction"]].copy()
    features = features.merge(labels, on="transaction_id", how="left", validate="one_to_one")

    train = features.loc[features["simulation_seed"].astype(int).isin(TRAIN_SEEDS)].copy()
    validation = features.loc[features["simulation_seed"].astype(int).isin(VALIDATION_SEEDS)].copy()
    if len(train) != 341708 or len(validation) != 84081:
        raise RuntimeError(f"Unexpected train/validation counts: {len(train)}/{len(validation)}")

    x_train = train[FEATURE_COLUMNS].replace([np.inf, -np.inf], np.nan).fillna(0)
    y_train = train["is_sar_transaction"].astype("int8").to_numpy()
    x_validation = validation[FEATURE_COLUMNS].replace([np.inf, -np.inf], np.nan).fillna(0)
    y_validation = validation["is_sar_transaction"].astype("int8").to_numpy()
    negative_count = int((y_train == 0).sum())
    positive_count = int(y_train.sum())
    scale_pos_weight = negative_count / max(positive_count, 1)

    args.output.mkdir(parents=True, exist_ok=True)
    experiments_dir = args.output / "experiments"
    manifests_dir = args.output / "manifests"
    evaluation_dir = args.output / "evaluation"
    selected_dir = args.output / "selected_model"
    for directory in (experiments_dir, manifests_dir, evaluation_dir, selected_dir):
        directory.mkdir(parents=True, exist_ok=True)

    candidates = CANDIDATES[:max(1, min(args.candidate_limit, len(CANDIDATES)))]
    experiment_rows = []
    for candidate in candidates:
        model = xgb.XGBClassifier(
            n_estimators=candidate["n_estimators"],
            max_depth=candidate["max_depth"],
            learning_rate=candidate["learning_rate"],
            subsample=candidate["subsample"],
            colsample_bytree=candidate["colsample_bytree"],
            min_child_weight=candidate["min_child_weight"],
            gamma=candidate["gamma"],
            reg_alpha=candidate["reg_alpha"],
            reg_lambda=candidate["reg_lambda"],
            scale_pos_weight=scale_pos_weight,
            objective="binary:logistic",
            eval_metric="aucpr",
            tree_method="hist",
            n_jobs=-1,
            random_state=42,
            early_stopping_rounds=50,
        )
        model.fit(x_train, y_train, eval_set=[(x_validation, y_validation)], verbose=False)
        scores = model.predict_proba(x_validation)[:, 1]
        threshold = threshold_for_policy(y_validation, scores)
        metrics = {
            "average_precision": float(average_precision_score(y_validation, scores)),
            "roc_auc": float(roc_auc_score(y_validation, scores)),
            **{key: threshold[key] for key in ("threshold", "precision", "recall", "false_positive_rate")},
        }
        predicted = (scores >= threshold["threshold"]).astype(int)
        tn, fp, fn, tp = confusion_matrix(y_validation, predicted, labels=[0, 1]).ravel()
        row = {
            "experiment_id": candidate["experiment_id"],
            **candidate,
            "scale_pos_weight": scale_pos_weight,
            **metrics,
            "f1": float(f1_score(y_validation, predicted)),
            "tp": int(tp),
            "fp": int(fp),
            "tn": int(tn),
            "fn": int(fn),
        }
        experiment_rows.append(row)
        experiment_path = experiments_dir / f"{candidate['experiment_id']}.json"
        experiment_path.write_text(json.dumps(row, indent=2), encoding="utf-8")

    experiments_df = pd.DataFrame(experiment_rows)
    experiments_df.to_csv(experiments_dir / "candidate_results.csv", index=False)
    experiments_df.to_json(experiments_dir / "candidate_results.json", orient="records", indent=2)

    selected_row = sorted(
        experiment_rows,
        key=lambda row: (
            row["average_precision"],
            row["precision"],
            -row["false_positive_rate"],
            row["recall"],
        ),
        reverse=True,
    )[0]
    selected_candidates = {row["experiment_id"]: row for row in candidates}
    selected_config = selected_candidates[selected_row["experiment_id"]]

    final_model = xgb.XGBClassifier(
        n_estimators=selected_config["n_estimators"],
        max_depth=selected_config["max_depth"],
        learning_rate=selected_config["learning_rate"],
        subsample=selected_config["subsample"],
        colsample_bytree=selected_config["colsample_bytree"],
        min_child_weight=selected_config["min_child_weight"],
        gamma=selected_config["gamma"],
        reg_alpha=selected_config["reg_alpha"],
        reg_lambda=selected_config["reg_lambda"],
        scale_pos_weight=scale_pos_weight,
        objective="binary:logistic",
        eval_metric="aucpr",
        tree_method="hist",
        n_jobs=-1,
        random_state=42,
    )
    final_model.fit(x_train, y_train, verbose=False)

    model_dir = ROOT / "artifacts" / "rebuilt_v2"
    model_dir.mkdir(parents=True, exist_ok=True)
    model_path = model_dir / "xgboost_transaction_v7.json"
    feature_path = model_dir / "xgboost_feature_columns_v7.json"
    final_model.save_model(model_path)
    feature_path.write_text(json.dumps(FEATURE_COLUMNS, indent=2), encoding="utf-8")

    train_scores = final_model.predict_proba(x_train)[:, 1]
    train_reference = np.sort(train_scores.astype(np.float64))
    reference_path = model_dir / "xgboost_v7_training_scores.npy"
    np.save(reference_path, train_reference)

    created = datetime.now(timezone.utc).isoformat()
    selection = {
        "selection_policy": "Validation-only ranking by Average Precision, then Precision, then lower False-Positive Rate, then Recall. Threshold eligibility requires Recall >= 0.25 and FPR <= 0.01; fallback rules are applied if no threshold is eligible.",
        "selected_experiment": selected_row["experiment_id"],
        "selected_threshold": selected_row["threshold"],
        "validation_metrics": selected_row,
        "test_seeds_locked": sorted(TEST_SEEDS),
        "test_status": "NOT_EVALUATED_BEFORE_FINAL_SELECTION",
    }
    (manifests_dir / "selection.json").write_text(json.dumps(selection, indent=2), encoding="utf-8")

    registry = {
        "model_type": "reconstructed",
        "model_version": "xgboost_transaction_v7",
        "historical_v6_reproduction": False,
        "label_type": "synthetic_amlsim_proxy",
        "artifact": str(model_path.relative_to(ROOT)),
        "artifact_sha256": sha256(model_path),
        "feature_manifest": str(feature_path.relative_to(ROOT)),
        "feature_manifest_sha256": sha256(feature_path),
        "normalization_reference": str(reference_path.relative_to(ROOT)),
        "normalization_reference_sha256": sha256(reference_path),
        "training_seeds": sorted(TRAIN_SEEDS),
        "validation_seed": 51,
        "test_seeds": sorted(TEST_SEEDS),
        "context_cutoff": "2017-06-07T00:00:00Z",
        "training_rows": int(len(train)),
        "validation_rows": int(len(validation)),
        "train_positive": int(y_train.sum()),
        "scale_pos_weight": scale_pos_weight,
        "selected_threshold": selected_row["threshold"],
        "selected_config": selected_config,
        "selection": selection,
        "dataset_fingerprints": {
            "accounts": sha256(accounts_path),
            "transactions": sha256(transactions_path),
            "transaction_split_ids": sha256(split_ids_path),
        },
        "software_versions": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "scikit_learn": sklearn.__version__,
            "xgboost": xgb.__version__,
        },
        "created_utc": created,
    }
    registry_path = model_dir / "xgboost_v7_registry.json"
    registry_path.write_text(json.dumps(registry, indent=2), encoding="utf-8")

    print(json.dumps({
        "status": "VALIDATION_SELECTED",
        "candidate_count": len(experiment_rows),
        "selected_experiment": selected_row["experiment_id"],
        "selected_validation_ap": selected_row["average_precision"],
        "selected_validation_precision": selected_row["precision"],
        "selected_validation_recall": selected_row["recall"],
        "selected_threshold": selected_row["threshold"],
        "artifact": str(model_path),
        "artifact_sha256": sha256(model_path),
        "test_evaluation": "NOT_RUN",
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
