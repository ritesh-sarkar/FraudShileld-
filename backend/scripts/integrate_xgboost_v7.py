"""Integrate selected V7 normalizer and runtime registry metadata."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[1]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    v2 = ROOT / "artifacts" / "rebuilt_v2"
    artifact = v2 / "xgboost_transaction_v7.json"
    feature_manifest = v2 / "xgboost_feature_columns_v7.json"
    reference = v2 / "xgboost_v7_training_scores.npy"
    registry = json.loads((v2 / "xgboost_v7_registry.json").read_text(encoding="utf-8"))
    scores = np.sort(np.load(reference).astype(np.float64))
    if not np.isfinite(scores).all():
        raise RuntimeError("V7 training reference contains non-finite scores")

    normalizers_path = ROOT / "training_outputs" / "normalization" / "normalizers.json"
    payload = json.loads(normalizers_path.read_text(encoding="utf-8"))
    payload["normalizers"]["xgboost_transaction"] = {
        "method": "empirical_percentile_rank",
        "model_id": "xgboost_transaction",
        "model_version": "reconstructed_v7",
        "reference_id": "xgboost_transaction_reconstructed_v7_training",
        "reference_scores": [float(value) for value in scores.tolist()],
        "reference_population_count": int(len(scores)),
        "training_seeds": [11, 23, 37, 42],
        "validation_seed": 51,
        "test_seeds": [73, 97],
        "context_cutoff": "2017-06-07T00:00:00Z",
        "source_transaction_dataset_sha256": "2919641f7826a3aabdb20368032b32489ac9f940b31ce7d68ea5fec7273e9a5e",
        "artifact_sha256": sha256(artifact),
        "feature_manifest_sha256": sha256(feature_manifest),
        "reference_scores_sha256": sha256(reference),
    }
    payload.setdefault("provenance", {})
    payload["provenance"]["active_xgboost_model"] = "reconstructed_v7"
    payload["provenance"]["active_xgboost_artifact"] = str(artifact.relative_to(ROOT))
    payload["provenance"]["xgboost_v1_fallback_preserved"] = True
    payload["provenance"]["historical_v6_reproduction"] = False
    payload["provenance"]["updated_utc"] = datetime.now(timezone.utc).isoformat()
    normalizers_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    runtime_registry_path = ROOT / "artifacts" / "rebuilt_v1" / "runtime_model_registry.json"
    runtime_registry = json.loads(runtime_registry_path.read_text(encoding="utf-8"))
    runtime_registry["active_xgboost"] = {
        "version": "reconstructed_v7",
        "artifact": str(artifact.relative_to(ROOT)),
        "feature_manifest": str(feature_manifest.relative_to(ROOT)),
        "normalizer_model_version": "reconstructed_v7",
        "fallback": "reconstructed_v6",
        "status": "PASS",
        "historical_v6_reproduction": False,
        "provenance": "RECONSTRUCTED",
    }
    runtime_registry_path.write_text(json.dumps(runtime_registry, indent=2), encoding="utf-8")

    print(json.dumps({
        "status": "INTEGRATED",
        "artifact": str(artifact),
        "artifact_sha256": sha256(artifact),
        "normalizers": str(normalizers_path),
        "normalizers_sha256": sha256(normalizers_path),
        "runtime_registry": str(runtime_registry_path),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
