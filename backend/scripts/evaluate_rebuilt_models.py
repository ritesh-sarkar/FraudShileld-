"""Final evaluation of rebuilt artifacts on untouched test seeds only."""
from __future__ import annotations

import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
import torch
import xgboost as xgb
from sklearn.metrics import (
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.feature_engineering.account_features import build_account_context_features
from backend.app.feature_engineering.transaction_features import (
    FEATURE_COLUMNS,
    build_transaction_features,
)
from backend.app.feature_engineering.anomaly_features import (
    ANOMALY_FEATURE_COLUMNS,
    build_anomaly_features,
)
from backend.app.models.mean_graphsage import MeanGraphSAGE
from backend.app.models.edge_mlp import EdgeMLP

EVIDENCE = ROOT / "FraudShield_Training_Evidence"
OUTPUT = ROOT / "training_outputs" / "rebuilt_v1_test_evaluation.json"
CUTOFF = pd.Timestamp("2017-06-07T00:00:00Z")
TEST_SEEDS = {73, 97}


def supervised_metrics(y_true: np.ndarray, scores: np.ndarray, threshold: float | None) -> dict:
    result = {
        "rows": int(len(y_true)),
        "positive_count": int(y_true.sum()),
        "average_precision": float(average_precision_score(y_true, scores)),
        "roc_auc": float(roc_auc_score(y_true, scores)),
    }
    if threshold is not None:
        predicted = (scores >= threshold).astype(int)
        matrix = confusion_matrix(y_true, predicted, labels=[0, 1]).tolist()
        result.update({
            "threshold": float(threshold),
            "precision": float(precision_score(y_true, predicted, zero_division=0)),
            "recall": float(recall_score(y_true, predicted, zero_division=0)),
            "f1": float(f1_score(y_true, predicted, zero_division=0)),
            "confusion_matrix": {"labels": [0, 1], "matrix": matrix},
        })
    return result


def per_seed_metrics(frame: pd.DataFrame, label_col: str, score_col: str, threshold: float | None) -> dict:
    return {
        str(seed): supervised_metrics(
            frame.loc[frame["simulation_seed"].astype(int) == seed, label_col].to_numpy(dtype=int),
            frame.loc[frame["simulation_seed"].astype(int) == seed, score_col].to_numpy(dtype=float),
            threshold,
        )
        for seed in sorted(TEST_SEEDS)
    }


def main() -> int:
    accounts = pd.read_csv(EVIDENCE / "02_source_data" / "accounts_all_seeds.csv")
    tx = pd.read_csv(EVIDENCE / "02_source_data" / "transactions_all_seeds.csv")
    output_dir = ROOT / "artifacts" / "rebuilt_v1"

    test_accounts = accounts.loc[accounts["simulation_seed"].astype(int).isin(TEST_SEEDS)].copy()
    test_tx = tx.loc[tx["simulation_seed"].astype(int).isin(TEST_SEEDS)].copy()

    results: dict[str, dict] = {}

    tx_features = build_transaction_features(tx, accounts, cutoff=CUTOFF)
    test_features = tx_features.loc[
        tx_features["simulation_seed"].astype(int).isin(TEST_SEEDS)
    ].copy()
    test_features = test_features.merge(
        tx[["transaction_id", "is_sar_transaction"]],
        on="transaction_id",
        how="left",
        validate="one_to_one",
    )

    xgb_model = xgb.XGBClassifier()
    xgb_model.load_model(output_dir / "xgboost_transaction_reconstructed_v6.json")
    xgb_columns = json.loads((output_dir / "xgboost_feature_columns_reconstructed_v6.json").read_text(encoding="utf-8"))
    x_test = test_features[xgb_columns].replace([np.inf, -np.inf], np.nan).fillna(0)
    xgb_scores = xgb_model.predict_proba(x_test)[:, 1]
    xgb_frame = test_features[["simulation_seed"]].copy()
    xgb_frame["label"] = test_features["is_sar_transaction"].astype(int)
    xgb_frame["score"] = xgb_scores
    xgb_results = supervised_metrics(
        xgb_frame["label"].to_numpy(dtype=int),
        xgb_frame["score"].to_numpy(dtype=float),
        0.9930387139320374,
    )
    xgb_results["per_seed"] = per_seed_metrics(xgb_frame, "label", "score", 0.9930387139320374)
    results["xgboost_transaction"] = xgb_results

    extra_bundle = joblib.load(output_dir / "extra_trees_account_reconstructed_v5.joblib")
    test_account_features = build_account_context_features(
        test_accounts,
        test_tx,
        cutoff=CUTOFF,
    ).reindex(test_accounts["account_id"].astype(str))
    extra_x = extra_bundle["imputer"].transform(
        test_account_features.reindex(columns=extra_bundle["feature_columns"])
    )
    extra_scores = extra_bundle["model"].predict_proba(extra_x)[:, 1]
    extra_frame = pd.DataFrame({
        "simulation_seed": test_accounts["simulation_seed"].astype(int).to_numpy(),
        "label": test_accounts["is_sar_member"].astype(int).to_numpy(),
        "score": extra_scores,
    })
    extra_results = supervised_metrics(
        extra_frame["label"].to_numpy(dtype=int),
        extra_frame["score"].to_numpy(dtype=float),
        float(extra_bundle["threshold"]),
    )
    extra_results["per_seed"] = per_seed_metrics(extra_frame, "label", "score", float(extra_bundle["threshold"]))
    results["extra_trees_account"] = extra_results

    anomaly_test = build_anomaly_features(test_features)
    if anomaly_test.columns.tolist() != ANOMALY_FEATURE_COLUMNS:
        raise RuntimeError("Isolation Forest test feature schema mismatch")
    if_bundle = joblib.load(output_dir / "isolation_forest_rebuilt_v1.joblib")
    if_raw = if_bundle["model"].score_samples(
        anomaly_test.reindex(columns=if_bundle["feature_columns"])
    )
    if_scores = np.clip(
        1.0 - np.searchsorted(if_bundle["reference_scores_sorted"], if_raw, side="right") /
        len(if_bundle["reference_scores_sorted"]),
        0,
        1,
    )
    if_frame = test_features[["simulation_seed"]].copy()
    if_frame["label"] = test_features["is_sar_transaction"].astype(int)
    if_frame["score"] = if_scores
    if_results = supervised_metrics(
        if_frame["label"].to_numpy(dtype=int),
        if_frame["score"].to_numpy(dtype=float),
        None,
    )
    if_results["per_seed"] = per_seed_metrics(if_frame, "label", "score", None)
    results["isolation_forest"] = if_results

    node_checkpoint = torch.load(
        output_dir / "graphsage_node_reconstructed_v5.pt",
        map_location="cpu",
        weights_only=True,
    )
    node_prep = joblib.load(output_dir / "graphsage_node_preprocessing_reconstructed_v5.joblib")
    node_features = build_account_context_features(
        test_accounts,
        test_tx,
        cutoff=CUTOFF,
    ).reindex(test_accounts["account_id"].astype(str))
    node_x = node_prep["scaler"].transform(
        node_prep["imputer"].transform(node_features.reindex(columns=node_prep["feature_columns"]))
    ).astype(np.float32)
    node_model = MeanGraphSAGE(
        int(node_checkpoint["input_dim"]),
        int(node_checkpoint["hidden_dim"]),
        int(node_checkpoint["embedding_dim"]),
    )
    node_model.load_state_dict(node_checkpoint["state_dict"])
    node_model.eval()
    account_ids = test_accounts["account_id"].astype(str).tolist()
    lookup = {account_id: index for index, account_id in enumerate(account_ids)}
    context_tx = test_tx.loc[
        pd.to_datetime(test_tx["timestamp"], utc=True) <= CUTOFF,
        ["sender_account_id", "receiver_account_id"],
    ]
    src = context_tx.sender_account_id.astype(str).map(lookup)
    dst = context_tx.receiver_account_id.astype(str).map(lookup)
    valid = src.notna() & dst.notna()
    src = src[valid].to_numpy(dtype=np.int64)
    dst = dst[valid].to_numpy(dtype=np.int64)
    rows = np.concatenate([dst, src])
    cols = np.concatenate([src, dst])
    degree = np.bincount(rows, minlength=len(account_ids)).astype(np.float32)
    values = 1.0 / np.maximum(degree[rows], 1.0)
    adjacency = torch.sparse_coo_tensor(
        torch.tensor(np.vstack([rows, cols]), dtype=torch.long),
        torch.tensor(values, dtype=torch.float32),
        (len(account_ids), len(account_ids)),
    ).coalesce()
    with torch.no_grad():
        logits, embeddings = node_model(torch.tensor(node_x, dtype=torch.float32), adjacency)
        node_scores = torch.sigmoid(logits).numpy()
    node_frame = pd.DataFrame({
        "simulation_seed": test_accounts["simulation_seed"].astype(int).to_numpy(),
        "label": test_accounts["is_sar_member"].astype(int).to_numpy(),
        "score": node_scores,
    })
    node_threshold = float(node_prep["threshold"])
    node_results = supervised_metrics(
        node_frame["label"].to_numpy(dtype=int),
        node_frame["score"].to_numpy(dtype=float),
        node_threshold,
    )
    node_results["per_seed"] = per_seed_metrics(node_frame, "label", "score", node_threshold)
    results["graphsage_node"] = node_results

    edge_checkpoint = torch.load(
        output_dir / "graphsage_edge_mlp_reconstructed_v5.pt",
        map_location="cpu",
        weights_only=True,
    )
    edge_model = EdgeMLP(int(edge_checkpoint["input_dim"]))
    edge_model.load_state_dict(edge_checkpoint["state_dict"])
    edge_model.eval()
    test_postcut_edges = test_tx.loc[
        pd.to_datetime(test_tx["timestamp"], utc=True) > CUTOFF
    ].copy()
    src = test_postcut_edges.sender_account_id.astype(str).map(lookup)
    dst = test_postcut_edges.receiver_account_id.astype(str).map(lookup)
    z_src = embeddings[src.fillna(0).to_numpy(dtype=np.int64)]
    z_dst = embeddings[dst.fillna(0).to_numpy(dtype=np.int64)]
    timestamps = pd.to_datetime(test_postcut_edges.timestamp, utc=True)
    hours = timestamps.dt.hour.to_numpy(dtype=np.float32)
    weekdays = timestamps.dt.dayofweek.to_numpy(dtype=np.float32)
    days = ((timestamps - CUTOFF).dt.total_seconds() / 86400.0).to_numpy(dtype=np.float32)
    max_days = max(float(np.nanmax(np.abs(days))), 1.0)
    amount = np.log1p(
        pd.to_numeric(test_postcut_edges.amount, errors="coerce").fillna(0).clip(lower=0).to_numpy(dtype=np.float32)
    )
    edge_x = np.concatenate([
        z_src,
        z_dst,
        np.abs(z_src - z_dst),
        z_src * z_dst,
        amount[:, None],
        np.sin(2 * np.pi * hours / 24)[:, None],
        np.cos(2 * np.pi * hours / 24)[:, None],
        np.sin(2 * np.pi * weekdays / 7)[:, None],
        np.cos(2 * np.pi * weekdays / 7)[:, None],
        (days / max_days)[:, None],
    ], axis=1).astype(np.float32)
    with torch.no_grad():
        edge_scores = torch.sigmoid(edge_model(torch.tensor(edge_x, dtype=torch.float32))).numpy()
    edge_registry = json.loads((output_dir / "graphsage_reconstruction_registry.json").read_text(encoding="utf-8"))
    edge_threshold = float(edge_registry["edge_validation_threshold"])
    edge_frame = test_postcut_edges[["simulation_seed"]].copy()
    edge_frame["label"] = test_postcut_edges["is_sar_transaction"].astype(int)
    edge_frame["score"] = edge_scores
    edge_results = supervised_metrics(
        edge_frame["label"].to_numpy(dtype=int),
        edge_frame["score"].to_numpy(dtype=float),
        edge_threshold,
    )
    edge_results["per_seed"] = per_seed_metrics(edge_frame, "label", "score", edge_threshold)
    results["graphsage_edge"] = edge_results

    report = {
        "status": "TEST_SEEDS_EVALUATED",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "test_seeds": [73, 97],
        "test_seed_role": "final held-out evaluation only",
        "test_data_used_for_fitting": False,
        "test_data_used_for_normalization": False,
        "synthetic_label_caveat": "AMLSim SAR labels are synthetic AML/typology proxy labels, not real-world fraud ground truth.",
        "software_versions": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "scikit_learn": sklearn.__version__,
            "xgboost": xgb.__version__,
            "torch": torch.__version__,
        },
        "models": results,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"status": "TEST_SEEDS_EVALUATED", "output": str(OUTPUT)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
