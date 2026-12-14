"""Central five-model inference orchestration.

This service is intentionally conservative: model failures are visible, live
mode is blocked without a state provider, and fusion is omitted unless every
required signal has a valid normalization reference.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import uuid

import numpy as np
import pandas as pd

from backend.app.feature_engineering.anomaly_features import build_anomaly_features
from backend.app.feature_engineering.account_features import build_account_context_features
from backend.app.feature_engineering.transaction_features import build_transaction_features
from backend.app.services.explainability import build_reasons
from backend.app.services.risk_fusion import fuse_validated_risk
from backend.app.services.transaction_guardian import decide
from backend.app.inference.context import ContextError, ContextProvider, PredictionEvent
from backend.app.inference.normalization import EmpiricalRankNormalizer


class InferenceBlocked(RuntimeError):
    """Raised when a request cannot safely be scored."""


@dataclass
class ModelAdapter:
    model_id: str
    model: Any
    version: str


class FraudShieldInferenceEngine:
    """Run the specialist models in dependency order and return JSON-safe data."""

    FEATURE_SCHEMA_VERSION = "transaction_v6/account_v5/anomaly_v1"
    MODEL_IDS = ("xgboost_transaction", "extra_trees_account", "graphsage_node", "graphsage_edge", "isolation_forest")

    def __init__(
        self,
        artifact_dir: Path,
        context_provider: ContextProvider,
        models: dict[str, Any] | None = None,
        normalizers: dict[str, EmpiricalRankNormalizer] | None = None,
    ) -> None:
        self.artifact_dir = Path(artifact_dir)
        self.context_provider = context_provider
        self.models = models if models is not None else {}
        self.normalizers = normalizers if normalizers is not None else {}
        self.rebuilt_artifacts = False
        self.model_version_override: dict[str, str] | None = None
        self.model_status: dict[str, dict[str, Any]] = {
            model_id: {"model_id": model_id, "status": "BLOCKED", "message": "not loaded"}
            for model_id in self.MODEL_IDS
        }

    @classmethod
    def from_artifacts(cls, artifact_dir: Path, context_provider: ContextProvider) -> "FraudShieldInferenceEngine":
        from backend.app.inference.artifact_validation import validate_artifact_files

        static_status = validate_artifact_files(artifact_dir)
        models: dict[str, Any] = {}
        load_errors: dict[str, str] = {}
        imports = {
            "xgboost_transaction": ("backend.app.models.xgboost_transaction", "XGBoostTransactionModel"),
            "extra_trees_account": ("backend.app.models.account_extra_trees", "ExtraTreesAccountModel"),
            "graphsage_node": ("backend.app.models.graphsage_node", "GraphSAGENodeModel"),
            "graphsage_edge": ("backend.app.models.graphsage_edge", "GraphSAGEEdgeModel"),
            "isolation_forest": ("backend.app.models.isolation_forest", "IsolationForestTransactionModel"),
        }
        import importlib
        for model_id, (module_name, class_name) in imports.items():
            if static_status[model_id].status == "BLOCKED":
                load_errors[model_id] = static_status[model_id].message or "artifact validation failed"
                continue
            try:
                module = importlib.import_module(module_name)
                constructor = getattr(module, class_name)
                models[model_id] = constructor(artifact_dir)
            except Exception as exc:
                load_errors[model_id] = f"{type(exc).__name__}: {exc}"
        engine = cls(artifact_dir, context_provider, models=models)
        for model_id in cls.MODEL_IDS:
            if model_id in models:
                engine.model_status[model_id] = {
                    "model_id": model_id,
                    "status": "PARTIAL",
                    "message": "Loaded; replay context and normalization references still required.",
                    "artifact_sha256": static_status[model_id].sha256,
                }
            else:
                engine.model_status[model_id] = {
                    "model_id": model_id,
                    "status": "BLOCKED",
                    "message": load_errors.get(model_id, "model unavailable"),
                }
        return engine

    @classmethod
    def from_rebuilt_artifacts(cls, rebuilt_dir: Path, context_provider: ContextProvider) -> "FraudShieldInferenceEngine":
        """Load only the separately versioned rebuilt artifacts after explicit reconstruction."""
        rebuilt_dir = Path(rebuilt_dir)
        imports = {
            "xgboost_transaction": ("backend.app.models.rebuilt_v1", "RebuiltXGBoostV7TransactionModel"),
            "extra_trees_account": ("backend.app.models.rebuilt_v1", "RebuiltExtraTreesAccountModel"),
            "graphsage_node": ("backend.app.models.rebuilt_v1", "RebuiltGraphSAGENodeModel"),
            "graphsage_edge": ("backend.app.models.rebuilt_v1", "RebuiltGraphSAGEEdgeModel"),
            "isolation_forest": ("backend.app.models.rebuilt_v1", "RebuiltIsolationForestTransactionModel"),
        }
        import importlib
        import json
        import hashlib

        models: dict[str, Any] = {}
        errors: dict[str, str] = {}
        registry = {}
        registry_path = rebuilt_dir / "xgboost_reconstruction_registry.json"
        if registry_path.is_file():
            registry = json.loads(registry_path.read_text(encoding="utf-8"))
        for model_id, (module_name, class_name) in imports.items():
            try:
                module = importlib.import_module(module_name)
                constructor = getattr(module, class_name)
                if model_id == "xgboost_transaction":
                    models[model_id] = constructor(rebuilt_dir, rebuilt_dir.parent / "rebuilt_v2")
                else:
                    models[model_id] = constructor(rebuilt_dir)
            except Exception as exc:
                errors[model_id] = f"{type(exc).__name__}: {exc}"
        engine = cls(rebuilt_dir, context_provider, models=models)
        engine.rebuilt_artifacts = True
        engine.model_version_override = {
            "xgboost_transaction": (
                "reconstructed_v7"
                if "xgboost_transaction" in models
                and getattr(models["xgboost_transaction"], "version", "") == "reconstructed_v7"
                else "reconstructed_v6_fallback"
            ),
            "extra_trees_account": "reconstructed_v5",
            "graphsage_node": "reconstructed_v5",
            "graphsage_edge": "reconstructed_v5",
            "isolation_forest": "rebuilt_v1",
        }
        hash_fields = {
            "xgboost_transaction": (
                "artifact_sha256",
                getattr(models.get("xgboost_transaction"), "active_artifact", rebuilt_dir / "xgboost_transaction_reconstructed_v6.json"),
            ),
            "extra_trees_account": ("artifact_sha256", rebuilt_dir / "extra_trees_account_reconstructed_v5.joblib"),
            "graphsage_node": ("node_artifact_sha256", rebuilt_dir / "graphsage_node_reconstructed_v5.pt"),
            "graphsage_edge": ("edge_artifact_sha256", rebuilt_dir / "graphsage_edge_mlp_reconstructed_v5.pt"),
            "isolation_forest": ("artifact_sha256", rebuilt_dir / "isolation_forest_rebuilt_v1.joblib"),
        }
        for model_id in cls.MODEL_IDS:
            if model_id in models:
                _, path = hash_fields[model_id]
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                engine.model_status[model_id] = {
                    "model_id": model_id,
                    "status": "PARTIAL",
                    "message": "Rebuilt artifact loaded; replay context and normalization references still required.",
                    "artifact_sha256": digest,
                }
            else:
                engine.model_status[model_id] = {
                    "model_id": model_id,
                    "status": "BLOCKED",
                    "message": errors.get(model_id, "rebuilt model unavailable"),
                }
        return engine

    def readiness(self) -> list[dict[str, Any]]:
        return [dict(status) for status in self.model_status.values()]

    def model_versions(self) -> dict[str, str]:
        if self.model_version_override is not None:
            return dict(self.model_version_override)
        return {
            "xgboost_transaction": "v6",
            "extra_trees_account": "v5",
            "graphsage_node": "v5",
            "graphsage_edge": "v5",
            "isolation_forest": "v1",
        }

    def _model_result(self, model_id: str, **values: Any) -> dict[str, Any]:
        result = {"model_id": model_id, "status": "BLOCKED", "raw_model_score": None, "rank_risk_score": None}
        result.update(values)
        return result

    @staticmethod
    def _finite_score(value: Any) -> float:
        score = float(value)
        if not np.isfinite(score):
            raise ValueError("model returned a non-finite score")
        return score

    def predict(self, event: PredictionEvent, mode: str, context_id: str) -> dict[str, Any]:
        started = datetime.now(timezone.utc)
        mode = str(mode).upper()
        if mode not in {"REPLAY", "LIVE"}:
            raise InferenceBlocked("model-backed inference requires REPLAY mode")
        resolver = getattr(self.context_provider, "resolve_for", None)
        snapshot = resolver(context_id, event) if resolver is not None else self.context_provider.resolve(context_id)
        if snapshot is None:
            raise InferenceBlocked(f"replay context is unavailable: {context_id}")
        try:
            snapshot.validate_for(event)
        except ContextError as exc:
            raise InferenceBlocked(str(exc)) from exc

        # The target is guaranteed to be last; all feature builders preserve
        # the target row and use only earlier history for causal aggregates.
        tx_features = build_transaction_features(
            pd.concat(
                [
                    snapshot.transactions.assign(timestamp=pd.to_datetime(snapshot.transactions.timestamp, utc=True)),
                    event.as_frame(snapshot.simulation_seed),
                ],
                ignore_index=True,
            ),
            snapshot.accounts,
            cutoff=pd.Timestamp(event.timestamp) - pd.Timedelta(nanoseconds=1),
        )
        target = tx_features[tx_features.transaction_id.astype(str) == event.transaction_id]
        if target.empty:
            raise InferenceBlocked("target event was filtered by the configured replay feature cutoff")
        target = target.tail(1).reset_index(drop=True)
        results: list[dict[str, Any]] = []

        # Transaction models are independent of account graph embeddings.
        xgb_result = self._model_result("xgboost_transaction")
        try:
            model = self.models["xgboost_transaction"]
            raw = self._finite_score(model.predict_risk(target)[0])
            xgb_result.update(status="PARTIAL", raw_model_score=raw)
            xgb_result["feature_count"] = len(model.feature_columns)
            if "xgboost_transaction" in self.normalizers:
                xgb_result["rank_risk_score"] = self.normalizers["xgboost_transaction"].normalize(raw)
                xgb_result["metadata"] = self.normalizers["xgboost_transaction"].metadata()
        except Exception as exc:
            xgb_result.update(error_code="MODEL_INFERENCE_FAILED", message=f"{type(exc).__name__}: {exc}")
        results.append(xgb_result)

        anomaly_result = self._model_result("isolation_forest")
        try:
            model = self.models["isolation_forest"]
            raw = self._finite_score(model.predict_anomaly(build_anomaly_features(target))[0])
            # Isolation Forest already returns an empirical rank. Applying a
            # second percentile transform would distort the anomaly signal.
            anomaly_result.update(
                status="PARTIAL",
                raw_model_score=raw,
                rank_risk_score=raw,
                metadata={"method": "empirical_rank_from_model_reference"},
            )
        except Exception as exc:
            anomaly_result.update(error_code="MODEL_INFERENCE_FAILED", message=f"{type(exc).__name__}: {exc}")
        results.append(anomaly_result)

        account_results: dict[str, dict[str, Any]] = {}
        account_features = build_account_context_features(
            snapshot.accounts,
            snapshot.transactions,
            cutoff=pd.Timestamp(event.timestamp) - pd.Timedelta(nanoseconds=1),
        )
        accounts = snapshot.accounts.copy()
        accounts["account_id"] = accounts["account_id"].astype(str)
        account_features.index = account_features.index.astype(str)
        relevant = {event.sender_account_id, event.receiver_account_id}

        extra_result = self._model_result("extra_trees_account")
        try:
            model = self.models["extra_trees_account"]
            scores = np.asarray(model.predict_risk(account_features.loc[accounts.account_id]), dtype=float)
            if not np.isfinite(scores).all():
                raise ValueError("model returned non-finite account scores")
            account_results = {aid: float(score) for aid, score in zip(accounts.account_id, scores)}
            selected = [account_results[aid] for aid in relevant if aid in account_results]
            raw = max(selected) if selected else None
            if raw is None:
                raise ValueError("request accounts are absent from Extra Trees output")
            extra_result.update(status="PARTIAL", raw_model_score=raw, metadata={"aggregation": "max(sender,receiver)"})
            if "extra_trees_account" in self.normalizers:
                extra_result["rank_risk_score"] = self.normalizers["extra_trees_account"].normalize(raw)
                extra_result["metadata"].update(self.normalizers["extra_trees_account"].metadata())
        except Exception as exc:
            extra_result.update(error_code="MODEL_INFERENCE_FAILED", message=f"{type(exc).__name__}: {exc}")
        results.append(extra_result)

        node_result = self._model_result("graphsage_node")
        edge_result = self._model_result("graphsage_edge")
        embeddings = None
        try:
            node_model = self.models["graphsage_node"]
            node_scores, embeddings = node_model.score_accounts(
                accounts,
                snapshot.transactions,
                cutoff=pd.Timestamp(event.timestamp) - pd.Timedelta(nanoseconds=1),
            )
            node_scores["account_id"] = node_scores["account_id"].astype(str)
            node_map = dict(zip(node_scores.account_id, node_scores.graphsage_risk.astype(float)))
            selected = [self._finite_score(node_map[aid]) for aid in relevant if aid in node_map]
            if not selected:
                raise ValueError("request accounts are absent from GraphSAGE Node output")
            node_raw = max(selected)
            node_result.update(status="PARTIAL", raw_model_score=node_raw, metadata={"aggregation": "max(sender,receiver)"})
            if "graphsage_node" in self.normalizers:
                node_result["rank_risk_score"] = self.normalizers["graphsage_node"].normalize(node_raw)
                node_result["metadata"].update(self.normalizers["graphsage_node"].metadata())
        except Exception as exc:
            node_result.update(error_code="MODEL_INFERENCE_FAILED", message=f"{type(exc).__name__}: {exc}")
        results.append(node_result)

        try:
            if embeddings is None:
                raise ValueError("GraphSAGE Node embeddings unavailable")
            edge_model = self.models["graphsage_edge"]
            edge_frame = event.as_frame(snapshot.simulation_seed)
            reference_timestamp = snapshot.reference_timestamp or event.timestamp
            edge_scores = np.asarray(
                edge_model.predict_risk(
                    edge_frame,
                    accounts.account_id.tolist(),
                    embeddings,
                    reference_timestamp=reference_timestamp,
                ),
                dtype=float,
            )
            edge_raw = self._finite_score(edge_scores[0])
            edge_result.update(status="PARTIAL", raw_model_score=edge_raw)
            if "graphsage_edge" in self.normalizers:
                edge_result["rank_risk_score"] = self.normalizers["graphsage_edge"].normalize(edge_raw)
                edge_result["metadata"] = self.normalizers["graphsage_edge"].metadata()
        except Exception as exc:
            edge_result.update(error_code="MODEL_INFERENCE_FAILED", message=f"{type(exc).__name__}: {exc}")
        results.append(edge_result)

        # The current policy accepts four normalized signals.  Extra Trees and
        # GraphSAGE Node remain independently reported; their max account score
        # is the explicit account aggregation input, never a hidden fifth model.
        rank_by_id = {result["model_id"]: result.get("rank_risk_score") for result in results}
        account_scores = [rank_by_id.get("extra_trees_account"), rank_by_id.get("graphsage_node")]
        account_rank = max((x for x in account_scores if x is not None), default=None)
        required = [rank_by_id.get("xgboost_transaction"), rank_by_id.get("graphsage_edge"), account_rank, rank_by_id.get("isolation_forest")]
        fusion = None
        guardian = None
        reasons: list[dict[str, Any]] = []
        if all(x is not None and np.isfinite(float(x)) and 0 <= float(x) <= 1 for x in required):
            fusion = fuse_validated_risk({
                "xgb_rank_risk": float(required[0]),
                "edge_rank_risk": float(required[1]),
                "account_rank_risk": float(required[2]),
                "anomaly_rank_risk": float(required[3]),
            })
            guardian = decide(fusion["fusion_risk"])
            reasons = build_reasons(fusion["component_scores"])
        status = "PASS" if fusion is not None else "PARTIAL"
        elapsed_ms = (datetime.now(timezone.utc) - started).total_seconds() * 1000
        return {
            "prediction_id": str(uuid.uuid4()),
            "transaction_id": event.transaction_id,
            "mode": mode,
            "context_id": context_id,
            "context_status": snapshot.completeness,
            "inference_status": status,
            "models": results,
            "fusion": fusion,
            "guardian": guardian,
            "reasons": reasons,
            "model_versions": self.model_versions(),
            "feature_schema_version": self.FEATURE_SCHEMA_VERSION,
            "policy_mode": "SIMULATION_ONLY",
            "disclaimer": "Synthetic AMLSim proxy data; relative risk only; simulation-only policy.",
            "timing_ms": round(elapsed_ms, 3),
        }
