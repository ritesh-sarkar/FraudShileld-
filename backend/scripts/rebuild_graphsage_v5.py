"""Reconstruct separately versioned GraphSAGE Node and Edge MLP artifacts."""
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
import torch
from sklearn.impute import SimpleImputer
from sklearn.metrics import average_precision_score, precision_recall_curve
from sklearn.preprocessing import StandardScaler
from torch import nn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.feature_engineering.account_features import build_account_context_features
from backend.app.models.mean_graphsage import MeanGraphSAGE
from backend.app.models.edge_mlp import EdgeMLP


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


def sparse_adjacency(account_ids: list[str], transactions: pd.DataFrame) -> torch.Tensor:
    lookup = {account_id: index for index, account_id in enumerate(account_ids)}
    tx = transactions.loc[
        pd.to_datetime(transactions["timestamp"], utc=True, errors="coerce") <= CUTOFF
    ].copy()
    src = tx["sender_account_id"].astype(str).map(lookup)
    dst = tx["receiver_account_id"].astype(str).map(lookup)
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
    return adjacency


def edge_features(
    transactions: pd.DataFrame,
    embeddings: np.ndarray,
    account_ids: list[str],
) -> np.ndarray:
    lookup = {account_id: index for index, account_id in enumerate(account_ids)}
    src = transactions["sender_account_id"].astype(str).map(lookup)
    dst = transactions["receiver_account_id"].astype(str).map(lookup)
    valid = src.notna() & dst.notna()
    src_index = src.fillna(0).to_numpy(dtype=np.int64)
    dst_index = dst.fillna(0).to_numpy(dtype=np.int64)
    z_src = embeddings[src_index]
    z_dst = embeddings[dst_index]
    timestamps = pd.to_datetime(transactions["timestamp"], utc=True, errors="coerce")
    hours = timestamps.dt.hour.to_numpy(dtype=np.float32)
    weekdays = timestamps.dt.dayofweek.to_numpy(dtype=np.float32)
    days = ((timestamps - CUTOFF).dt.total_seconds() / 86400.0).to_numpy(dtype=np.float32)
    max_days = max(float(np.nanmax(np.abs(days))), 1.0)
    amount = np.log1p(
        pd.to_numeric(transactions["amount"], errors="coerce").fillna(0).clip(lower=0).to_numpy(dtype=np.float32)
    )
    features = np.concatenate([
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
    features[~valid.to_numpy()] = 0.0
    return features


def choose_threshold(y_true: np.ndarray, scores: np.ndarray) -> float:
    precision, recall, thresholds = precision_recall_curve(y_true, scores)
    if len(thresholds) == 0:
        raise RuntimeError("Validation threshold selection produced no thresholds")
    f1 = 2 * precision[:-1] * recall[:-1] / (precision[:-1] + recall[:-1] + 1e-12)
    return float(thresholds[int(np.argmax(f1))])


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence", type=Path, default=ROOT / "FraudShield_Training_Evidence")
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts" / "rebuilt_v1")
    args = parser.parse_args()

    evidence = args.evidence.resolve()
    accounts_path = evidence / "02_source_data" / "accounts_all_seeds.csv"
    transactions_path = evidence / "02_source_data" / "transactions_all_seeds.csv"
    edge_ids_path = evidence / "03_sampling_ids" / "graphsage_edge_mlp_v5_train_sample_ids.csv"
    missing = [str(path) for path in (accounts_path, transactions_path, edge_ids_path) if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Missing recovered evidence: {missing}")

    accounts = pd.read_csv(accounts_path)
    tx = pd.read_csv(
        transactions_path,
        usecols=[
            "transaction_id",
            "sender_account_id",
            "receiver_account_id",
            "amount",
            "timestamp",
            "is_sar_transaction",
            "simulation_seed",
            "split_role",
        ],
    )
    edge_ids = pd.read_csv(edge_ids_path)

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
    if set(edge_ids["split_role"]) != {"train"}:
        raise RuntimeError("Edge training sample contains non-training roles")
    if set(edge_ids["simulation_seed"].astype(int)) != TRAIN_SEEDS:
        raise RuntimeError("Edge training sample does not contain exactly the train seeds")

    authorized_accounts = accounts.loc[
        accounts["simulation_seed"].astype(int).isin(TRAIN_SEEDS | VALIDATION_SEEDS)
    ].copy()
    authorized_tx = tx.loc[
        tx["simulation_seed"].astype(int).isin(TRAIN_SEEDS | VALIDATION_SEEDS)
    ].copy()
    authorized_tx = authorized_tx.loc[
        pd.to_datetime(authorized_tx["timestamp"], utc=True) <= CUTOFF
    ].copy()

    account_features = build_account_context_features(
        authorized_accounts,
        authorized_tx,
        cutoff=CUTOFF,
    )
    account_ids = authorized_accounts["account_id"].astype(str).tolist()
    account_features = account_features.reindex(account_ids)
    feature_columns = account_features.columns.tolist()

    account_meta = authorized_accounts.set_index("account_id")
    train_mask = authorized_accounts["simulation_seed"].astype(int).isin(TRAIN_SEEDS).to_numpy()
    validation_mask = authorized_accounts["simulation_seed"].astype(int).isin(VALIDATION_SEEDS).to_numpy()
    node_labels = account_meta.loc[account_ids, "is_sar_member"].astype("int8").to_numpy()

    train_features = account_features.loc[authorized_accounts.loc[train_mask, "account_id"].astype(str)]
    imputer = SimpleImputer(strategy="median")
    scaler = StandardScaler()
    x_train = imputer.fit_transform(train_features)
    scaler.fit(x_train)
    x_all = scaler.transform(imputer.transform(account_features)).astype(np.float32)

    adjacency = sparse_adjacency(account_ids, authorized_tx)
    x_tensor = torch.tensor(x_all, dtype=torch.float32)
    y_tensor = torch.tensor(node_labels, dtype=torch.float32)
    train_tensor = torch.tensor(train_mask, dtype=torch.bool)
    validation_tensor = torch.tensor(validation_mask, dtype=torch.bool)

    torch.manual_seed(2025)
    np.random.seed(2025)
    model = MeanGraphSAGE(
        input_dim=x_all.shape[1],
        hidden_dim=64,
        embedding_dim=32,
        dropout=0.25,
    )
    optimizer = torch.optim.Adam(model.parameters(), lr=1e-3, weight_decay=1e-5)
    train_y = y_tensor[train_tensor]
    pos = max(float(train_y.sum()), 1.0)
    neg = max(float(len(train_y) - train_y.sum()), 1.0)
    pos_weight = torch.tensor([neg / pos], dtype=torch.float32)

    best_ap = -1.0
    best_epoch = -1
    best_state = None
    for epoch in range(1, 101):
        model.train()
        optimizer.zero_grad(set_to_none=True)
        logits, _ = model(x_tensor, adjacency)
        loss = torch.nn.functional.binary_cross_entropy_with_logits(
            logits[train_tensor],
            y_tensor[train_tensor],
            pos_weight=pos_weight,
        )
        loss.backward()
        optimizer.step()

        model.eval()
        with torch.no_grad():
            logits, _ = model(x_tensor, adjacency)
            scores = torch.sigmoid(logits[validation_tensor]).numpy()
            ap = average_precision_score(y_tensor[validation_tensor].numpy(), scores)
        if ap > best_ap:
            best_ap = float(ap)
            best_epoch = epoch
            best_state = {key: value.detach().cpu().clone() for key, value in model.state_dict().items()}

    model.load_state_dict(best_state)
    model.eval()
    with torch.no_grad():
        _, embeddings = model(x_tensor, adjacency)
        embeddings = embeddings.numpy()
        node_logits, _ = model(x_tensor, adjacency)
        node_scores = torch.sigmoid(node_logits).numpy()

    node_threshold = choose_threshold(
        y_tensor[validation_tensor].numpy(),
        node_scores[validation_tensor],
    )
    train_node_scores = node_scores[train_mask]
    sorted_node_scores = np.sort(train_node_scores.astype(np.float64))

    args.output.mkdir(parents=True, exist_ok=True)
    node_checkpoint_path = args.output / "graphsage_node_reconstructed_v5.pt"
    node_preprocessing_path = args.output / "graphsage_node_preprocessing_reconstructed_v5.joblib"
    node_reference_path = args.output / "graphsage_node_reconstructed_v5_training_scores.npy"

    torch.save({
        "state_dict": best_state,
        "input_dim": x_all.shape[1],
        "hidden_dim": 64,
        "embedding_dim": 32,
        "feature_columns": feature_columns,
        "selected_model_seed": 2025,
        "best_epoch": best_epoch,
        "context_cutoff_utc": CUTOFF.isoformat(),
    }, node_checkpoint_path)
    joblib.dump({
        "imputer": imputer,
        "scaler": scaler,
        "feature_columns": feature_columns,
        "threshold": node_threshold,
    }, node_preprocessing_path)
    np.save(node_reference_path, sorted_node_scores)

    tx_lookup = tx.set_index("transaction_id")
    edge_sample = edge_ids.drop(columns=["is_sar_transaction"]).merge(
        tx_lookup[
            ["sender_account_id", "receiver_account_id", "amount", "timestamp", "is_sar_transaction", "simulation_seed", "split_role"]
        ],
        left_on="transaction_id",
        right_index=True,
        how="left",
        validate="one_to_one",
    )
    if len(edge_sample) != 15352 or edge_sample["is_sar_transaction"].isna().any():
        raise RuntimeError("Edge sample IDs do not fully match source training transactions")
    train_edge_features = edge_features(edge_sample, embeddings, account_ids)
    train_edge_labels = edge_sample["is_sar_transaction"].astype("int8").to_numpy()

    validation_edges = tx.loc[
        (tx["simulation_seed"].astype(int).isin(VALIDATION_SEEDS))
        & (pd.to_datetime(tx["timestamp"], utc=True) > CUTOFF)
    ].copy()
    validation_edge_features = edge_features(validation_edges, embeddings, account_ids)
    validation_edge_labels = validation_edges["is_sar_transaction"].astype("int8").to_numpy()

    edge_model = EdgeMLP(input_dim=train_edge_features.shape[1], dropout=0.25)
    edge_optimizer = torch.optim.Adam(edge_model.parameters(), lr=1e-3, weight_decay=1e-5)
    edge_x = torch.tensor(train_edge_features, dtype=torch.float32)
    edge_y = torch.tensor(train_edge_labels, dtype=torch.float32)
    val_edge_x = torch.tensor(validation_edge_features, dtype=torch.float32)
    edge_pos = max(float(edge_y.sum()), 1.0)
    edge_neg = max(float(len(edge_y) - edge_y.sum()), 1.0)
    edge_pos_weight = torch.tensor([edge_neg / edge_pos], dtype=torch.float32)

    best_edge_ap = -1.0
    best_edge_epoch = -1
    best_edge_state = None
    for epoch in range(1, 101):
        edge_model.train()
        edge_optimizer.zero_grad(set_to_none=True)
        logits = edge_model(edge_x)
        loss = torch.nn.functional.binary_cross_entropy_with_logits(
            logits,
            edge_y,
            pos_weight=edge_pos_weight,
        )
        loss.backward()
        edge_optimizer.step()

        edge_model.eval()
        with torch.no_grad():
            val_scores = torch.sigmoid(edge_model(val_edge_x)).numpy()
            ap = average_precision_score(validation_edge_labels, val_scores)
        if ap > best_edge_ap:
            best_edge_ap = float(ap)
            best_edge_epoch = epoch
            best_edge_state = {key: value.detach().cpu().clone() for key, value in edge_model.state_dict().items()}

    edge_model.load_state_dict(best_edge_state)
    edge_model.eval()
    with torch.no_grad():
        val_scores = torch.sigmoid(edge_model(val_edge_x)).numpy()
        train_edge_scores = torch.sigmoid(edge_model(edge_x)).numpy()
    edge_threshold = choose_threshold(validation_edge_labels, val_scores)
    sorted_edge_scores = np.sort(train_edge_scores.astype(np.float64))

    edge_checkpoint_path = args.output / "graphsage_edge_mlp_reconstructed_v5.pt"
    edge_reference_path = args.output / "graphsage_edge_reconstructed_v5_training_scores.npy"
    torch.save({
        "state_dict": best_edge_state,
        "input_dim": train_edge_features.shape[1],
        "embedding_dim": 32,
        "negative_to_positive_training_ratio": 100.0,
        "selected_epoch": best_edge_epoch,
        "context_cutoff_utc": CUTOFF.isoformat(),
    }, edge_checkpoint_path)
    np.save(edge_reference_path, sorted_edge_scores)

    created = datetime.now(timezone.utc).isoformat()
    registry = {
        "rebuild_version": "reconstructed_v5",
        "status": "RECONSTRUCTED",
        "created_utc": created,
        "node_artifact": str(node_checkpoint_path.relative_to(ROOT)),
        "node_artifact_sha256": sha256(node_checkpoint_path),
        "node_preprocessing": str(node_preprocessing_path.relative_to(ROOT)),
        "node_preprocessing_sha256": sha256(node_preprocessing_path),
        "edge_artifact": str(edge_checkpoint_path.relative_to(ROOT)),
        "edge_artifact_sha256": sha256(edge_checkpoint_path),
        "node_reference_scores": str(node_reference_path.relative_to(ROOT)),
        "node_reference_scores_sha256": sha256(node_reference_path),
        "edge_reference_scores": str(edge_reference_path.relative_to(ROOT)),
        "edge_reference_scores_sha256": sha256(edge_reference_path),
        "training_seeds": sorted(TRAIN_SEEDS),
        "validation_seeds": sorted(VALIDATION_SEEDS),
        "test_seeds": sorted(TEST_SEEDS),
        "context_cutoff": CUTOFF.isoformat(),
        "node_training_accounts": int(train_mask.sum()),
        "validation_accounts": int(validation_mask.sum()),
        "edge_training_rows": len(edge_sample),
        "edge_positive_rows": int(edge_sample["is_sar_transaction"].sum()),
        "edge_negative_rows": int(len(edge_sample) - edge_sample["is_sar_transaction"].sum()),
        "node_model_config": {
            "hidden_dim": 64,
            "embedding_dim": 32,
            "dropout": 0.25,
            "learning_rate": 0.001,
            "weight_decay": 1e-5,
            "model_seed": 2025,
            "epochs": 100,
            "selected_epoch": best_epoch,
        },
        "edge_model_config": {
            "input_dim": train_edge_features.shape[1],
            "hidden_dims": [128, 64],
            "dropout": 0.25,
            "learning_rate": 0.001,
            "weight_decay": 1e-5,
            "epochs": 100,
            "selected_epoch": best_edge_epoch,
        },
        "node_validation_threshold": node_threshold,
        "edge_validation_threshold": edge_threshold,
        "source_accounts_dataset_sha256": sha256(accounts_path),
        "source_transaction_dataset_sha256": sha256(transactions_path),
        "software_versions": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "scikit_learn": sklearn.__version__,
            "torch": torch.__version__,
            "joblib": joblib.__version__,
        },
    }
    registry_path = args.output / "graphsage_reconstruction_registry.json"
    registry_path.write_text(json.dumps(registry, indent=2), encoding="utf-8")

    normalizers_path = ROOT / "training_outputs" / "normalization" / "normalizers.json"
    try:
        payload = json.loads(normalizers_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        payload = {"version": 1, "normalizers": {}}
    normalizers = payload.setdefault("normalizers", {})
    normalizers["graphsage_node"] = {
        "method": "empirical_percentile_rank",
        "model_id": "graphsage_node",
        "model_version": "reconstructed_v5",
        "reference_id": "graphsage_node_reconstructed_v5_training",
        "reference_scores": [float(value) for value in sorted_node_scores.tolist()],
        "reference_population_count": len(sorted_node_scores),
        "training_seeds": sorted(TRAIN_SEEDS),
        "validation_seeds": sorted(VALIDATION_SEEDS),
        "test_seeds": sorted(TEST_SEEDS),
    }
    normalizers["graphsage_edge"] = {
        "method": "empirical_percentile_rank",
        "model_id": "graphsage_edge",
        "model_version": "reconstructed_v5",
        "reference_id": "graphsage_edge_reconstructed_v5_training",
        "reference_scores": [float(value) for value in sorted_edge_scores.tolist()],
        "reference_population_count": len(sorted_edge_scores),
        "training_seeds": sorted(TRAIN_SEEDS),
        "validation_seeds": sorted(VALIDATION_SEEDS),
        "test_seeds": sorted(TEST_SEEDS),
    }
    payload["provenance"] = {
        "status": "PARTIAL_RECONSTRUCTION",
        "created_utc": created,
        "rebuilt_graphsage_artifacts": [
            str(node_checkpoint_path.relative_to(ROOT)),
            str(edge_checkpoint_path.relative_to(ROOT)),
        ],
    }
    normalizers_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    print(json.dumps({
        "status": "RECONSTRUCTED",
        "node_artifact": str(node_checkpoint_path),
        "node_artifact_sha256": sha256(node_checkpoint_path),
        "edge_artifact": str(edge_checkpoint_path),
        "edge_artifact_sha256": sha256(edge_checkpoint_path),
        "node_train_accounts": int(train_mask.sum()),
        "node_validation_accounts": int(validation_mask.sum()),
        "edge_train_rows": len(edge_sample),
        "node_validation_ap": best_ap,
        "edge_validation_ap": best_edge_ap,
        "registry": str(registry_path),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
