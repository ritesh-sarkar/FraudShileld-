from pathlib import Path
import json
import hashlib

import numpy as np
import pandas as pd
import xgboost as xgb

from backend.app.inference.context import InMemoryContextProvider
from backend.app.inference.normalization import normalizers_from_training
from backend.app.inference.orchestrator import FraudShieldInferenceEngine
from backend.app.models.rebuilt_v1 import RebuiltXGBoostV7TransactionModel


ROOT = Path(__file__).resolve().parents[1]
V2 = ROOT / "artifacts" / "rebuilt_v2"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def test_v7_artifact_manifest_and_registry():
    registry = json.loads((V2 / "xgboost_v7_registry.json").read_text(encoding="utf-8"))
    assert registry["model_type"] == "reconstructed"
    assert registry["model_version"] == "xgboost_transaction_v7"
    assert registry["historical_v6_reproduction"] is False
    assert registry["label_type"] == "synthetic_amlsim_proxy"
    assert registry["selected_config"]["experiment_id"] == "F_depth6_lr10"
    assert registry["training_seeds"] == [11, 23, 37, 42]
    assert registry["validation_seed"] == 51
    assert registry["test_seeds"] == [73, 97]
    assert registry["artifact_sha256"] == sha256(V2 / "xgboost_transaction_v7.json")


def test_v7_loader_feature_schema_and_finite_output():
    model = RebuiltXGBoostV7TransactionModel(
        ROOT / "artifacts" / "rebuilt_v1",
        V2,
    )
    assert model.version == "reconstructed_v7"
    assert len(model.feature_columns) == 22
    features = pd.DataFrame({column: [0.1, 0.2] for column in model.feature_columns})
    scores = model.predict_risk(features)
    assert scores.shape == (2,)
    assert np.isfinite(scores).all()
    assert np.all((scores >= 0.0) & (scores <= 1.0))


def test_v7_normalizer_matches_active_model():
    normalizers = normalizers_from_training(ROOT)
    item = normalizers["xgboost_transaction"]
    assert item.reference_id == "xgboost_transaction_reconstructed_v7_training"
    assert item.reference_scores
    assert np.isfinite(item.reference_scores).all()


def test_central_engine_prefers_v7_then_falls_back():
    engine = FraudShieldInferenceEngine.from_rebuilt_artifacts(
        ROOT / "artifacts" / "rebuilt_v1",
        InMemoryContextProvider([]),
    )
    xgb_model = engine.models["xgboost_transaction"]
    assert getattr(xgb_model, "version", "") == "reconstructed_v7"
    assert engine.model_versions()["xgboost_transaction"] == "reconstructed_v7"
    assert engine.model_status["xgboost_transaction"]["artifact_sha256"] == sha256(V2 / "xgboost_transaction_v7.json")

    fallback = RebuiltXGBoostV7TransactionModel(
        ROOT / "artifacts" / "rebuilt_v1",
        ROOT / "artifacts" / "missing_rebuilt_v2",
    )
    assert fallback.version == "reconstructed_v6_fallback"
