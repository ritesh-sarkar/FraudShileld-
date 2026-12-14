"""Read-only wrappers for the separately versioned rebuilt V1 artifacts."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import torch
import xgboost as xgb

from backend.app.models.edge_mlp import EdgeMLP
from backend.app.models.mean_graphsage import MeanGraphSAGE


def artifact_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _require_registry_artifact(rebuilt_dir: Path, registry_key: str, filename: str) -> tuple[Path, dict]:
    registry_path = rebuilt_dir / "rebuild_registry.json"
    registry = {}
    if registry_path.is_file():
        registry = json.loads(registry_path.read_text(encoding="utf-8"))
    path = rebuilt_dir / filename
    if not path.is_file():
        raise FileNotFoundError(filename)
    expected = registry.get(registry_key)
    if expected and artifact_sha256(path) != expected:
        raise RuntimeError(f"REBUILT_ARTIFACT_HASH_MISMATCH: {filename}")
    return path, registry


class RebuiltXGBoostTransactionModel:
    def __init__(self, rebuilt_dir: Path):
        path = Path(rebuilt_dir) / "xgboost_transaction_reconstructed_v6.json"
        if not path.is_file():
            raise FileNotFoundError(path)
        columns_path = Path(rebuilt_dir) / "xgboost_feature_columns_reconstructed_v6.json"
        if not columns_path.is_file():
            raise FileNotFoundError(columns_path)
        self.feature_columns = json.loads(columns_path.read_text(encoding="utf-8"))
        self.model = xgb.XGBClassifier()
        self.model.load_model(path)

    def predict_risk(self, features: pd.DataFrame) -> np.ndarray:
        x = features.reindex(columns=self.feature_columns).replace([np.inf, -np.inf], np.nan).fillna(0)
        return self.model.predict_proba(x)[:, 1]


class RebuiltXGBoostV7TransactionModel:
    def __init__(self, rebuilt_v1_dir: Path, rebuilt_v2_dir: Path | None = None):
        rebuilt_v1_dir = Path(rebuilt_v1_dir)
        rebuilt_v2_dir = Path(rebuilt_v2_dir) if rebuilt_v2_dir is not None else rebuilt_v1_dir.parent / "rebuilt_v2"
        v7_path = rebuilt_v2_dir / "xgboost_transaction_v7.json"
        v7_columns = rebuilt_v2_dir / "xgboost_feature_columns_v7.json"
        v7_available = v7_path.is_file() and v7_columns.is_file()
        if v7_available:
            self.feature_columns = json.loads(v7_columns.read_text(encoding="utf-8"))
            self.model = xgb.XGBClassifier()
            self.model.load_model(v7_path)
            self.version = "reconstructed_v7"
            self.active_artifact = v7_path
            return

        v1_path = rebuilt_v1_dir / "xgboost_transaction_reconstructed_v6.json"
        v1_columns = rebuilt_v1_dir / "xgboost_feature_columns_reconstructed_v6.json"
        if not v1_path.is_file() or not v1_columns.is_file():
            raise FileNotFoundError("No usable reconstructed XGBoost artifact")
        self.feature_columns = json.loads(v1_columns.read_text(encoding="utf-8"))
        self.model = xgb.XGBClassifier()
        self.model.load_model(v1_path)
        self.version = "reconstructed_v6_fallback"
        self.active_artifact = v1_path

    def predict_risk(self, features: pd.DataFrame) -> np.ndarray:
        x = features.reindex(columns=self.feature_columns).replace([np.inf, -np.inf], np.nan).fillna(0)
        return self.model.predict_proba(x)[:, 1]


class RebuiltExtraTreesAccountModel:
    def __init__(self, rebuilt_dir: Path):
        path = Path(rebuilt_dir) / "extra_trees_account_reconstructed_v5.joblib"
        if not path.is_file():
            raise FileNotFoundError(path)
        bundle = joblib.load(path)
        self.imputer = bundle["imputer"]
        self.model = bundle["model"]
        self.feature_columns = list(bundle["feature_columns"])
        self.threshold = float(bundle["threshold"])

    def predict_risk(self, features: pd.DataFrame) -> np.ndarray:
        x = features.reindex(columns=self.feature_columns)
        x = self.imputer.transform(x)
        return self.model.predict_proba(x)[:, 1]


class RebuiltGraphSAGENodeModel:
    def __init__(self, rebuilt_dir: Path):
        rebuilt_dir = Path(rebuilt_dir)
        checkpoint_path = rebuilt_dir / "graphsage_node_reconstructed_v5.pt"
        prep_path = rebuilt_dir / "graphsage_node_preprocessing_reconstructed_v5.joblib"
        if not checkpoint_path.is_file() or not prep_path.is_file():
            raise FileNotFoundError("rebuilt GraphSAGE Node artifacts")
        checkpoint = torch.load(checkpoint_path, map_location="cpu", weights_only=True)
        prep = joblib.load(prep_path)
        self.imputer = prep["imputer"]
        self.scaler = prep["scaler"]
        self.feature_columns = list(prep["feature_columns"])
        self.threshold = float(prep["threshold"])
        self.model = MeanGraphSAGE(
            int(checkpoint["input_dim"]),
            int(checkpoint["hidden_dim"]),
            int(checkpoint["embedding_dim"]),
        )
        self.model.load_state_dict(checkpoint["state_dict"])
        self.model.eval()

    def score_accounts(self, accounts: pd.DataFrame, transactions: pd.DataFrame, cutoff):
        from backend.app.feature_engineering.account_features import build_account_context_features

        features = build_account_context_features(
            accounts,
            transactions,
            cutoff=cutoff,
        ).reindex(accounts.account_id.astype(str))
        x = features.reindex(columns=self.feature_columns)
        x = self.scaler.transform(self.imputer.transform(x)).astype(np.float32)
        ids = accounts.account_id.astype(str).tolist()
        lookup = {account_id: index for index, account_id in enumerate(ids)}
        tx = transactions.loc[
            pd.to_datetime(transactions.timestamp, utc=True) <= cutoff,
            ["sender_account_id", "receiver_account_id"],
        ]
        src = tx.sender_account_id.astype(str).map(lookup)
        dst = tx.receiver_account_id.astype(str).map(lookup)
        valid = src.notna() & dst.notna()
        src = src[valid].to_numpy(dtype=np.int64)
        dst = dst[valid].to_numpy(dtype=np.int64)
        rows = np.concatenate([dst, src])
        cols = np.concatenate([src, dst])
        degree = np.bincount(rows, minlength=len(ids)).astype(np.float32)
        values = 1.0 / np.maximum(degree[rows], 1.0)
        adjacency = torch.sparse_coo_tensor(
            torch.tensor(np.vstack([rows, cols]), dtype=torch.long),
            torch.tensor(values, dtype=torch.float32),
            (len(ids), len(ids)),
        ).coalesce()
        with torch.no_grad():
            logits, embeddings = self.model(torch.tensor(x, dtype=torch.float32), adjacency)
            risks = torch.sigmoid(logits).numpy()
        return pd.DataFrame({"account_id": ids, "graphsage_risk": risks}), embeddings.numpy()


class RebuiltGraphSAGEEdgeModel:
    def __init__(self, rebuilt_dir: Path):
        checkpoint_path = Path(rebuilt_dir) / "graphsage_edge_mlp_reconstructed_v5.pt"
        if not checkpoint_path.is_file():
            raise FileNotFoundError(checkpoint_path)
        checkpoint = torch.load(checkpoint_path, map_location="cpu", weights_only=True)
        self.embedding_dim = int(checkpoint["embedding_dim"])
        self.model = EdgeMLP(int(checkpoint["input_dim"]))
        self.model.load_state_dict(checkpoint["state_dict"])
        self.model.eval()

    def predict_risk(self, transactions: pd.DataFrame, account_ids: list[str], embeddings: np.ndarray, reference_timestamp=None):
        lookup = {str(account): index for index, account in enumerate(account_ids)}
        src = transactions.sender_account_id.astype(str).map(lookup)
        dst = transactions.receiver_account_id.astype(str).map(lookup)
        valid = src.notna() & dst.notna()
        src_index = src.fillna(0).to_numpy(dtype=np.int64)
        dst_index = dst.fillna(0).to_numpy(dtype=np.int64)
        z_src = embeddings[src_index]
        z_dst = embeddings[dst_index]
        timestamps = pd.to_datetime(transactions.timestamp, utc=True)
        hours = timestamps.dt.hour.to_numpy(dtype=np.float32)
        weekdays = timestamps.dt.dayofweek.to_numpy(dtype=np.float32)
        reference = (
            pd.Timestamp(reference_timestamp).tz_convert("UTC")
            if reference_timestamp is not None
            else timestamps.min()
        )
        days = ((timestamps - reference).dt.total_seconds() / 86400.0).to_numpy(dtype=np.float32)
        max_days = max(float(np.nanmax(np.abs(days))), 1.0)
        amount = np.log1p(pd.to_numeric(transactions.amount, errors="coerce").fillna(0).clip(lower=0).to_numpy(dtype=np.float32))
        x = np.concatenate([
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
            scores = torch.sigmoid(self.model(torch.tensor(x, dtype=torch.float32))).numpy()
        scores[~valid.to_numpy()] = 0.0
        return scores


class RebuiltIsolationForestTransactionModel:
    def __init__(self, rebuilt_dir: Path):
        path = Path(rebuilt_dir) / "isolation_forest_rebuilt_v1.joblib"
        if not path.is_file():
            raise FileNotFoundError(path)
        bundle = joblib.load(path)
        self.model = bundle["model"]
        self.feature_columns = list(bundle["feature_columns"])
        self.reference_sorted = np.asarray(bundle["reference_scores_sorted"], dtype=np.float32)

    def predict_anomaly(self, features: pd.DataFrame) -> np.ndarray:
        x = features.reindex(columns=self.feature_columns).replace([np.inf, -np.inf], np.nan).fillna(0)
        raw = self.model.score_samples(x)
        return np.clip(1.0 - np.searchsorted(self.reference_sorted, raw, side="right") / len(self.reference_sorted), 0, 1)
