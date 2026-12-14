from pathlib import Path
import hashlib
import json

import joblib
import numpy as np

from backend.app.inference.normalization import normalization_readiness


ROOT = Path(__file__).resolve().parents[1]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def test_rebuilt_isolation_forest_training_population_is_auditable():
    output = ROOT / "artifacts" / "rebuilt_v1"
    registry = json.loads((output / "rebuild_registry.json").read_text(encoding="utf-8"))
    ids_path = output / "fit_transaction_ids.csv"

    assert registry["rebuild_version"] == "rebuilt_v1"
    assert registry["reference_population_count"] == 60000
    assert registry["artifact_sha256"] == _sha256(output / "isolation_forest_rebuilt_v1.joblib")
    assert registry["fit_transaction_ids_sha256"] == _sha256(ids_path)
    assert registry["reference_scores_sha256"] == _sha256(output / "reference_scores_sorted.npy")

    ids = __import__("pandas").read_csv(ids_path)
    assert len(ids) == 60000
    assert ids["transaction_id"].nunique() == 60000
    assert set(ids["split_role"]) == {"train"}
    assert set(ids["simulation_seed"]) == {11, 23, 37, 42}
    assert not set(ids["simulation_seed"]) & {51, 73, 97}

    bundle = joblib.load(output / "isolation_forest_rebuilt_v1.joblib")
    scores = np.asarray(bundle["reference_scores_sorted"], dtype=np.float32)
    assert scores.shape == (60000,)
    assert np.isfinite(scores).all()
    assert np.all(scores[:-1] <= scores[1:])
    assert bundle["feature_columns"] == [
        "log_amount",
        "s_prior_count_log",
        "r_prior_count_log",
        "p_prior_count_log",
        "amount_vs_s_prior_avg",
        "amount_vs_r_prior_avg",
        "amount_vs_p_prior_avg",
        "amount_to_sender_deposit",
        "amount_to_receiver_deposit",
        "hour_sin",
        "hour_cos",
        "dow_sin",
        "dow_cos",
    ]


def test_rebuilt_isolation_forest_normalizer_isolated_ready():
    readiness = normalization_readiness(ROOT)
    assert readiness.status == "READY"
    assert readiness.components["isolation_forest"] == "READY"
    assert readiness.components["xgboost_transaction"] == "READY"
    assert readiness.components["extra_trees_account"] == "READY"
    assert readiness.components["graphsage_node"] == "READY"
    assert readiness.components["graphsage_edge"] == "READY"


def test_rebuilt_xgboost_and_extra_trees_are_training_only():
    import pandas as pd
    import xgboost as xgb

    output = ROOT / "artifacts" / "rebuilt_v1"
    xgb_registry = json.loads((output / "xgboost_reconstruction_registry.json").read_text(encoding="utf-8"))
    extra_registry = json.loads((output / "extra_trees_reconstruction_registry.json").read_text(encoding="utf-8"))

    assert xgb_registry["training_seeds"] == [11, 23, 37, 42]
    assert xgb_registry["validation_seeds"] == [51]
    assert xgb_registry["test_seeds"] == [73, 97]
    assert xgb_registry["reference_population_count"] == 341708
    assert xgb_registry["artifact_sha256"] == _sha256(output / "xgboost_transaction_reconstructed_v6.json")

    model = xgb.XGBClassifier()
    model.load_model(output / "xgboost_transaction_reconstructed_v6.json")
    assert model.get_booster().num_features() == 22

    assert extra_registry["training_seeds"] == [11, 23, 37, 42]
    assert extra_registry["validation_seeds"] == [51]
    assert extra_registry["test_seeds"] == [73, 97]
    assert extra_registry["reference_population_count"] == 5784
    assert extra_registry["artifact_sha256"] == _sha256(output / "extra_trees_account_reconstructed_v5.joblib")


def test_rebuilt_graphsage_artifacts_are_loadable_and_training_only():
    import joblib
    import torch

    output = ROOT / "artifacts" / "rebuilt_v1"
    registry = json.loads((output / "graphsage_reconstruction_registry.json").read_text(encoding="utf-8"))

    assert registry["training_seeds"] == [11, 23, 37, 42]
    assert registry["validation_seeds"] == [51]
    assert registry["test_seeds"] == [73, 97]
    assert registry["node_training_accounts"] == 5784
    assert registry["validation_accounts"] == 1446
    assert registry["edge_training_rows"] == 15352
    assert registry["node_artifact_sha256"] == _sha256(output / "graphsage_node_reconstructed_v5.pt")
    assert registry["edge_artifact_sha256"] == _sha256(output / "graphsage_edge_mlp_reconstructed_v5.pt")

    node = torch.load(output / "graphsage_node_reconstructed_v5.pt", map_location="cpu", weights_only=True)
    edge = torch.load(output / "graphsage_edge_mlp_reconstructed_v5.pt", map_location="cpu", weights_only=True)
    prep = joblib.load(output / "graphsage_node_preprocessing_reconstructed_v5.joblib")
    assert node["input_dim"] == 35
    assert node["hidden_dim"] == 64
    assert node["embedding_dim"] == 32
    assert edge["input_dim"] == 134
    assert edge["embedding_dim"] == 32
    assert len(prep["feature_columns"]) == 35


def test_rebuilt_inference_factory_loads_all_five_models():
    from backend.app.inference.context import InMemoryContextProvider
    from backend.app.inference.orchestrator import FraudShieldInferenceEngine
    from backend.app.inference.normalization import normalizers_from_training

    engine = FraudShieldInferenceEngine.from_rebuilt_artifacts(
        ROOT / "artifacts" / "rebuilt_v1",
        InMemoryContextProvider([]),
    )
    engine.normalizers = normalizers_from_training(ROOT)

    assert engine.rebuilt_artifacts is True
    assert all(engine.model_status[model_id]["status"] == "PARTIAL" for model_id in engine.MODEL_IDS)
    assert set(engine.model_versions()) == set(engine.MODEL_IDS)
    assert set(engine.normalizers) == set(engine.MODEL_IDS)


def test_trusted_replay_context_executes_rebuilt_models():
    from backend.app.inference.context import (
        InMemoryContextProvider,
        PredictionEvent,
        load_trusted_replay_context_file,
    )
    from backend.app.inference.orchestrator import FraudShieldInferenceEngine
    from backend.app.inference.normalization import normalizers_from_training

    context_path = ROOT / "training_outputs" / "replay_contexts" / "replay_seed11_36419.json"
    snapshot = load_trusted_replay_context_file(
        context_path,
        ROOT / "FraudShield_Training_Evidence",
    )
    engine = FraudShieldInferenceEngine.from_rebuilt_artifacts(
        ROOT / "artifacts" / "rebuilt_v1",
        InMemoryContextProvider([snapshot]),
    )
    engine.normalizers = normalizers_from_training(ROOT)
    event_payload = json.loads(context_path.read_text(encoding="utf-8"))["target_transaction"]
    event = PredictionEvent(
        transaction_id=event_payload["transaction_id"],
        timestamp=event_payload["timestamp"],
        sender_account_id=event_payload["sender_account_id"],
        receiver_account_id=event_payload["receiver_account_id"],
        amount=event_payload["amount"],
    )
    result = engine.predict(event, "REPLAY", snapshot.context_id)

    assert result["mode"] == "REPLAY"
    assert result["fusion"] is not None
    assert result["guardian"] is not None
    assert all(item["status"] != "BLOCKED" for item in result["models"])
