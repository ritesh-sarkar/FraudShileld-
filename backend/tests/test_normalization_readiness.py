import json

from backend.app.inference.normalization import normalization_readiness


def test_missing_normalization_is_blocked_without_demo_fallback(tmp_path):
    readiness = normalization_readiness(tmp_path)
    assert readiness.status == "BLOCKED"
    assert readiness.reason == "Training-derived normalizer artifact unavailable"
    assert all(
        readiness.components[model_id] == "BLOCKED"
        for model_id in ("xgboost_transaction", "extra_trees_account", "graphsage_node", "graphsage_edge")
    )


def test_invalid_normalization_json_is_invalid(tmp_path):
    path = tmp_path / "training_outputs" / "normalization"
    path.mkdir(parents=True)
    (path / "normalizers.json").write_text("{bad", encoding="utf-8")
    readiness = normalization_readiness(tmp_path)
    assert readiness.status == "INVALID"


def test_normalization_schema_requires_version_and_normalizers(tmp_path):
    path = tmp_path / "training_outputs" / "normalization"
    path.mkdir(parents=True)
    (path / "normalizers.json").write_text(json.dumps({"normalizers": {}}), encoding="utf-8")
    readiness = normalization_readiness(tmp_path)
    assert readiness.status == "INVALID"


def test_valid_training_normalization_artifact_is_ready(tmp_path):
    path = tmp_path / "training_outputs" / "normalization"
    path.mkdir(parents=True)
    normalizers = {}
    versions = {
        "xgboost_transaction": "v6",
        "extra_trees_account": "v5",
        "graphsage_node": "v5",
        "graphsage_edge": "v5",
    }
    for model_id, model_version in versions.items():
        normalizers[model_id] = {
            "reference_id": f"{model_id}_training_v1",
            "model_version": model_version,
            "method": "empirical_percentile_rank",
            "reference_scores": [0.1, 0.2, 0.3, 0.4, 0.5],
        }
    (path / "normalizers.json").write_text(json.dumps({
        "version": 1,
        "reference_dataset_fingerprint": "authorized-training-fingerprint",
        "split_role": "training",
        "normalizers": normalizers,
    }), encoding="utf-8")
    readiness = normalization_readiness(tmp_path)
    assert readiness.status in {"READY", "PARTIAL"}
    assert readiness.sha256 is not None
    assert all(
        readiness.components[model_id] == "READY"
        for model_id in versions
    )


def test_normalizer_rejects_wrong_model_version(tmp_path):
    path = tmp_path / "training_outputs" / "normalization"
    path.mkdir(parents=True)
    normalizers = {}
    for model_id, model_version in {
        "xgboost_transaction": "v6",
        "extra_trees_account": "v5",
        "graphsage_node": "v5",
        "graphsage_edge": "v5",
    }.items():
        normalizers[model_id] = {
            "reference_id": f"{model_id}_training_v1",
            "model_version": model_version,
            "method": "empirical_percentile_rank",
            "reference_scores": [0.1, 0.2, 0.3],
        }
    normalizers["xgboost_transaction"]["model_version"] = "wrong"
    (path / "normalizers.json").write_text(json.dumps({
        "version": 1,
        "normalizers": normalizers,
    }), encoding="utf-8")
    readiness = normalization_readiness(tmp_path)
    assert readiness.status == "PARTIAL"
    assert readiness.components["xgboost_transaction"] == "BLOCKED"


def test_normalizer_rejects_nonfinite_or_unsorted_scores(tmp_path):
    path = tmp_path / "training_outputs" / "normalization"
    path.mkdir(parents=True)
    normalizers = {}
    for model_id, model_version in {
        "xgboost_transaction": "v6",
        "extra_trees_account": "v5",
        "graphsage_node": "v5",
        "graphsage_edge": "v5",
    }.items():
        normalizers[model_id] = {
            "reference_id": f"{model_id}_training_v1",
            "model_version": model_version,
            "method": "empirical_percentile_rank",
            "reference_scores": [0.1, 0.2, 0.3],
        }
    normalizers["extra_trees_account"]["reference_scores"] = [0.3, float("inf"), 0.2]
    (path / "normalizers.json").write_text(json.dumps({
        "version": 1,
        "normalizers": normalizers,
    }), encoding="utf-8")
    readiness = normalization_readiness(tmp_path)
    assert readiness.components["extra_trees_account"] == "BLOCKED"
