"""Safe, read-only artifact validation and runtime readiness reporting."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from hashlib import sha256
import json
from pathlib import Path
from typing import Any, Callable


EXPECTED_ARTIFACTS = {
    "xgboost_transaction": "xgboost_transaction_v6.json",
    "extra_trees_account": "extra_trees_account_v5.joblib",
    "graphsage_node": "graphsage_node_v5.pt",
    "graphsage_edge": "graphsage_edge_mlp_v5.pt",
    "isolation_forest": "isolation_forest_transaction_v1.joblib",
}
# Companion files are deserialized alongside a model but are not models.
# Each is verified under the model it belongs to, and a mismatch blocks that model.
COMPANION_ARTIFACTS = {
    "xgboost_transaction": ("xgboost_feature_columns_v6.json",),
    "graphsage_node": ("graphsage_node_preprocessing_v5.joblib",),
}
# Reviewed hashes for the immutable local baseline inspected on 2026-12-03.
# The GraphSAGE preprocessing companion was re-hashed on 2026-12-10 and added
# only after the recomputed digest matched the previously recorded value.
# A mismatch fails closed before any serialized artifact is loaded.
#
# Trust boundary: this allowlist lives in the same repository as the artifacts.
# It detects accidental or out-of-band modification of a file; it does not
# protect against an attacker who can change the allowlist and the file together.
EXPECTED_SHA256 = {
    "xgboost_transaction": "6564ea213815de2dd9572b3681c905491a7c13cadf2b7bc6eb3af589fbd95c59",
    "extra_trees_account": "ab5b9d5ae34463e798cb7122005f1c1d350a5ae5fb30f5a2ed44c9e085e08dbc",
    "graphsage_node": "025d8cfc529b20b4f2738ba36e4547eef7fed21fcea17ff4d37e1cb329130b0f",
    "graphsage_edge": "40e69dbee9d8c428a15b94613dd2a582ca29b3cf3b1aa5d04287fbb8b995e14e",
    "isolation_forest": "b8d7629663fe3d154c09dbf79b7f81477256d61768f97af4c2f435c6024c82b4",
    "xgboost_feature_columns_v6.json": "2ac0c17df318e9cd950b8bdeb673a8f276e1b230198c28482c2b4069ce676d10",
    "graphsage_node_preprocessing_v5.joblib": "c7181fc4300ddb5524e46b309151ffd95a6e3268a9c0047fbd309980398f114e",
    "model_registry.json": "78172ba671756b59dc61954c29348ec7b8a18a29a659cdc123f4fbda5a8dc6b8",
}


@dataclass
class ModelValidation:
    model_id: str
    status: str = "BLOCKED"
    artifact: str | None = None
    sha256: str | None = None
    checks: dict[str, bool] = field(default_factory=dict)
    supported_modes: list[str] = field(default_factory=list)
    message: str | None = None
    error_code: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def safe_artifact_path(artifact_dir: Path, filename: str) -> Path:
    """Resolve a fixed manifest filename below the trusted artifact directory."""
    root = artifact_dir.resolve()
    path = (root / filename).resolve()
    if path.parent != root or path.name != filename:
        raise ValueError("artifact path escapes the configured artifact directory")
    if not path.is_file():
        raise FileNotFoundError(filename)
    return path


def artifact_sha256(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def require_allowlisted_artifact(artifact_dir: Path, filename: str) -> Path:
    """Validate existence and hash before any artifact deserialization."""
    path = safe_artifact_path(artifact_dir, filename)
    actual = artifact_sha256(path)
    primary_names = {
        "xgboost_transaction_v6.json": "xgboost_transaction",
        "extra_trees_account_v5.joblib": "extra_trees_account",
        "graphsage_node_v5.pt": "graphsage_node",
        "graphsage_edge_mlp_v5.pt": "graphsage_edge",
        "isolation_forest_transaction_v1.joblib": "isolation_forest",
    }
    expected = EXPECTED_SHA256.get(primary_names.get(filename, filename))
    if expected is None:
        raise RuntimeError(f"COMPANION_NOT_ALLOWLISTED: {filename}")
    if actual != expected:
        raise RuntimeError(f"ARTIFACT_HASH_MISMATCH: {filename}")
    return path


def validate_artifact_files(artifact_dir: Path) -> dict[str, ModelValidation]:
    """Check fixed local artifacts without deserializing them.

    Hashes are reported for review. A deployment should compare them with a
    separately reviewed allowlist before enabling model-backed serving.
    """
    results: dict[str, ModelValidation] = {}
    for model_id, filename in EXPECTED_ARTIFACTS.items():
        result = ModelValidation(model_id=model_id, artifact=filename)
        try:
            path = safe_artifact_path(artifact_dir, filename)
            result.sha256 = artifact_sha256(path)
            hash_ok = result.sha256 == EXPECTED_SHA256.get(model_id)
            result.checks = {
                "exists": True,
                "regular_file": True,
                "sha256_computed": True,
                "sha256_allowlisted": hash_ok,
            }
            if not hash_ok:
                result.status = "BLOCKED"
                result.error_code = "ARTIFACT_HASH_MISMATCH"
                result.message = "Artifact hash is not in the reviewed immutable allowlist."
            else:
                result.status = "PARTIAL"
                result.message = "Artifact is present; loader and context checks are pending."
        except (OSError, ValueError) as exc:
            result.checks = {"exists": False}
            result.error_code = "ARTIFACT_UNAVAILABLE"
            result.message = str(exc)
        results[model_id] = result
    companion_contracts = {
        "xgboost_transaction": ("xgboost_feature_columns_v6.json",),
        "graphsage_node": ("graphsage_node_preprocessing_v5.joblib",),
    }
    for model_id, filenames in companion_contracts.items():
        result = results[model_id]
        for filename in filenames:
            check_name = f"companion_{filename}_allowlisted"
            try:
                companion = safe_artifact_path(artifact_dir, filename)
                companion_hash = artifact_sha256(companion)
                hash_ok = companion_hash == EXPECTED_SHA256.get(filename)
                result.checks[check_name] = hash_ok
                if not hash_ok:
                    result.status = "BLOCKED"
                    result.error_code = "COMPANION_ARTIFACT_HASH_MISMATCH"
                    result.message = f"Companion artifact hash mismatch: {filename}"
            except (OSError, ValueError) as exc:
                result.checks[check_name] = False
                result.status = "BLOCKED"
                result.error_code = "COMPANION_ARTIFACT_MISSING"
                result.message = f"Companion artifact unavailable: {filename}"
    try:
        registry = require_allowlisted_artifact(artifact_dir, "model_registry.json")
        json.loads(registry.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError, RuntimeError) as exc:
        for result in results.values():
            result.checks["model_registry_allowlisted"] = False
            if result.status != "BLOCKED":
                result.status = "BLOCKED"
                result.error_code = "COMPANION_ARTIFACT_INVALID"
                result.message = f"Model registry companion is unavailable or invalid: {exc}"
    # The feature manifest is a companion contract, not a model itself.
    try:
        manifest = require_allowlisted_artifact(artifact_dir, "xgboost_feature_columns_v6.json")
        columns = json.loads(manifest.read_text(encoding="utf-8"))
        if not isinstance(columns, list) or len(columns) != 22 or len(set(columns)) != len(columns):
            raise ValueError("XGBoost feature manifest must contain 22 unique names")
        results["xgboost_transaction"].checks["feature_manifest_22_columns"] = True
        results["xgboost_transaction"].metadata["feature_columns"] = columns
    except (OSError, ValueError, json.JSONDecodeError, RuntimeError) as exc:
        result = results["xgboost_transaction"]
        result.status = "BLOCKED"
        result.error_code = "FEATURE_MANIFEST_INVALID"
        result.message = str(exc)
    return results


def run_loader_smoke(
    artifact_dir: Path,
    loaders: dict[str, Callable[[Path], Any]],
) -> dict[str, ModelValidation]:
    """Load each trusted artifact independently and classify loader failures.

    This function deliberately does not invent model inputs.  The loader itself
    is checked here; model-specific contract smoke checks belong in the adapter
    tests where safe, schema-valid fixtures can be supplied.
    """
    results = validate_artifact_files(artifact_dir)
    for model_id, loader in loaders.items():
        result = results.setdefault(model_id, ModelValidation(model_id=model_id))
        if result.status == "BLOCKED":
            continue
        try:
            loader(artifact_dir)
            result.checks["loader_import_and_deserialize"] = True
            result.status = "PARTIAL"
            result.message = "Artifact loaded; full causal replay context remains to be validated."
        except Exception as exc:  # isolate one model's dependency/runtime failure
            result.status = "BLOCKED"
            result.checks["loader_import_and_deserialize"] = False
            result.error_code = "MODEL_LOAD_FAILED"
            result.message = f"{type(exc).__name__}: {exc}"
    return results
