"""Deterministic score normalization for model-backed fusion.

A single-request score cannot be converted to a meaningful percentile without a
trusted reference distribution. The normalizer therefore requires an explicit
reference and never performs hidden per-request ranking.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
import hashlib
from typing import Any

import numpy as np
import pandas as pd


class NormalizationError(ValueError):
    """Raised when a score reference is missing or malformed."""


@dataclass(frozen=True)
class EmpiricalRankNormalizer:
    model_id: str
    reference_id: str
    reference_scores: tuple[float, ...]

    def __post_init__(self) -> None:
        values = np.asarray(self.reference_scores, dtype=float)
        if values.size == 0 or not np.isfinite(values).all():
            raise NormalizationError(f"{self.model_id} reference scores must be finite and non-empty")
        if np.any(values[1:] < values[:-1]):
            raise NormalizationError(f"{self.model_id} reference scores must be sorted")
        object.__setattr__(self, "reference_scores", tuple(values.tolist()))

    def normalize(self, score: float) -> float:
        value = float(score)
        if not np.isfinite(value):
            raise NormalizationError(f"{self.model_id} score is not finite")
        ranks = np.searchsorted(np.asarray(self.reference_scores), value, side="right")
        return float(np.clip(ranks / len(self.reference_scores), 0.0, 1.0))

    def metadata(self) -> dict[str, str]:
        return {
            "method": "empirical_percentile_rank",
            "reference_id": self.reference_id,
            "model_id": self.model_id,
        }


def normalizers_from_demo(root: Path) -> dict[str, EmpiricalRankNormalizer]:
    """Build explicit replay references from the immutable demo score tables.

    These references only normalize scores; they are not labels and are never
    used as a fallback prediction source. If a deployment does not approve the
    held-out reference, it should pass an empty mapping and withhold fusion.
    """
    demo_dir = Path(root) / "demo_data"
    tx_path = demo_dir / "demo_transactions_all_test.csv"
    account_path = demo_dir / "demo_account_risks.csv"
    if not tx_path.is_file() or not account_path.is_file():
        return {}
    tx = pd.read_csv(tx_path, usecols=["xgboost_risk", "graph_edge_risk", "xgb_rank_risk", "edge_rank_risk", "anomaly_score"])
    accounts = pd.read_csv(account_path, usecols=["extra_trees_or_rf_risk", "graphsage_risk"])
    mapping = {
        "xgboost_transaction": tx["xgboost_risk"],
        "graphsage_edge": tx["graph_edge_risk"],
        "isolation_forest": tx["anomaly_score"],
        "extra_trees_account": accounts["extra_trees_or_rf_risk"],
        "graphsage_node": accounts["graphsage_risk"],
    }
    return {
        model_id: EmpiricalRankNormalizer(
            model_id=model_id,
            reference_id="heldout_demo_scores_v1",
            reference_scores=tuple(sorted(float(v) for v in values if np.isfinite(float(v)))),
        )
        for model_id, values in mapping.items()
    }


def normalizers_from_training(root: Path) -> dict[str, EmpiricalRankNormalizer]:
    """Load only explicitly approved training/calibration normalizers.

    No held-out demo score table is used.  An absent candidate artifact means
    normalization is unavailable and fusion must remain withheld.
    """
    path = Path(root) / "training_outputs" / "normalization" / "normalizers.json"
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if payload.get("version") not in {"1", 1}:
        return {}
    if not isinstance(payload.get("normalizers"), dict):
        return {}
    model_versions = {
        "xgboost_transaction": "v6",
        "extra_trees_account": "v5",
        "graphsage_node": "v5",
        "graphsage_edge": "v5",
        "isolation_forest": "v1",
    }
    required = set(model_versions) - {"isolation_forest"}
    normalizers: dict[str, EmpiricalRankNormalizer] = {}
    for model_id in required:
        item = payload["normalizers"].get(model_id)
        if not isinstance(item, dict):
            return {}
        try:
            if item.get("method") != "empirical_percentile_rank":
                return {}
            allowed_versions = (
                {"v1", "rebuilt_v1"}
                if model_id == "isolation_forest"
                else (
                    {"v6", "reconstructed_v6", "reconstructed_v7"}
                    if model_id == "xgboost_transaction"
                    else (
                        {"v5", "reconstructed_v5"}
                        if model_id in {"extra_trees_account", "graphsage_node", "graphsage_edge"}
                        else {model_versions[model_id]}
                    )
                )
            )
            if item.get("model_version") not in allowed_versions:
                return {}
            if not isinstance(item.get("reference_id"), str) or not item["reference_id"].strip():
                return {}
            if not isinstance(item.get("reference_scores"), list):
                return {}
            scores = tuple(float(v) for v in item["reference_scores"])
            if not scores or any(not np.isfinite(v) for v in scores):
                return {}
            if any(scores[index] > scores[index + 1] for index in range(len(scores) - 1)):
                return {}
            normalizers[model_id] = EmpiricalRankNormalizer(
                model_id=model_id,
                reference_id=str(item["reference_id"]),
                reference_scores=scores,
            )
        except (KeyError, TypeError, ValueError, NormalizationError):
            return {}
    isolation_item = payload["normalizers"].get("isolation_forest")
    if isinstance(isolation_item, dict):
        try:
            if isolation_item.get("method") == "empirical_percentile_rank":
                if isolation_item.get("model_version") in {"v1", "rebuilt_v1"}:
                    reference_id = isolation_item.get("reference_id")
                    if isinstance(reference_id, str) and reference_id.strip():
                        scores = tuple(float(v) for v in isolation_item["reference_scores"])
                        if scores and all(np.isfinite(v) for v in scores):
                            if not any(scores[index] > scores[index + 1] for index in range(len(scores) - 1)):
                                normalizers["isolation_forest"] = EmpiricalRankNormalizer(
                                    model_id="isolation_forest",
                                    reference_id=reference_id,
                                    reference_scores=scores,
                                )
        except (KeyError, TypeError, ValueError, NormalizationError):
            pass
    return normalizers


@dataclass(frozen=True)
class NormalizationReadiness:
    status: str
    reason: str
    components: dict[str, str]
    artifact: str | None = None
    sha256: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reason": self.reason,
            "components": dict(self.components),
            "artifact": self.artifact,
            "sha256": self.sha256,
        }


def normalization_readiness(root: Path) -> NormalizationReadiness:
    """Derive normalization readiness without demo/test fallback."""
    path = Path(root) / "training_outputs" / "normalization" / "normalizers.json"
    if not path.is_file():
        return NormalizationReadiness(
            status="BLOCKED",
            reason="Training-derived normalizer artifact unavailable",
            components={
                "xgboost_transaction": "BLOCKED",
                "extra_trees_account": "BLOCKED",
                "graphsage_node": "BLOCKED",
                "graphsage_edge": "BLOCKED",
                "isolation_forest": "READY",
            },
            artifact=str(path.relative_to(Path(root))) if path.is_relative_to(Path(root)) else str(path),
        )
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return NormalizationReadiness(
            status="INVALID",
            reason=f"Invalid normalization artifact: {type(exc).__name__}",
            components={
                "xgboost_transaction": "BLOCKED",
                "extra_trees_account": "BLOCKED",
                "graphsage_node": "BLOCKED",
                "graphsage_edge": "BLOCKED",
                "isolation_forest": "READY",
            },
            artifact=str(path.relative_to(Path(root))) if path.is_relative_to(Path(root)) else str(path),
        )
    required = {
        "xgboost_transaction",
        "extra_trees_account",
        "graphsage_node",
        "graphsage_edge",
        "isolation_forest",
    }
    if payload.get("version") is None or not isinstance(payload.get("normalizers"), dict):
        return NormalizationReadiness(
            status="INVALID",
            reason="Missing normalization version or normalizers object",
            components={model_id: "BLOCKED" for model_id in required},
            artifact=str(path.relative_to(Path(root))) if path.is_relative_to(Path(root)) else str(path),
        )
    if payload.get("version") not in {"1", 1}:
        return NormalizationReadiness(
            status="INVALID",
            reason="Unsupported normalization schema version",
            components={model_id: "BLOCKED" for model_id in required},
            artifact=str(path.relative_to(Path(root))) if path.is_relative_to(Path(root)) else str(path),
        )
    normalizers = normalizers_from_training(root)
    components: dict[str, str] = {}
    payload_normalizers = payload["normalizers"]
    for model_id in sorted(required):
        if model_id in normalizers:
            components[model_id] = "READY"
            continue
        item = payload_normalizers.get(model_id)
        if model_id in {"isolation_forest", "xgboost_transaction", "extra_trees_account", "graphsage_node", "graphsage_edge"} and isinstance(item, dict):
            try:
                scores = tuple(float(value) for value in item.get("reference_scores", []))
                allowed_versions = (
                    {"v1", "rebuilt_v1"}
                    if model_id == "isolation_forest"
                    else (
                        {"v6", "reconstructed_v6", "reconstructed_v7"}
                        if model_id == "xgboost_transaction"
                        else {"v5", "reconstructed_v5"}
                    )
                )
                if (
                    item.get("method") == "empirical_percentile_rank"
                    and item.get("model_version") in allowed_versions
                    and item.get("reference_id")
                    and scores
                    and np.isfinite(scores).all()
                    and not any(scores[index] > scores[index + 1] for index in range(len(scores) - 1))
                ):
                    components[model_id] = "READY"
                    continue
            except (TypeError, ValueError):
                pass
        components[model_id] = "BLOCKED"
    missing = [model_id for model_id, state in components.items() if state == "BLOCKED"]
    status = "READY" if not missing else "PARTIAL"
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return NormalizationReadiness(
        status=status,
        reason="All required components validated" if not missing else "Required normalized components unavailable",
        components=components,
        artifact=str(path.relative_to(Path(root))) if path.is_relative_to(Path(root)) else str(path),
        sha256=digest,
    )
