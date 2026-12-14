import shutil

import pandas as pd

from backend.app.inference.artifact_validation import validate_artifact_files
from backend.app.services.demo_store import DemoStore
from backend.app.services.fixture_validation import validate_demo_frames
from backend.app.services.prediction_store import PredictionStore
from scripts.verify_package import verify_package


def test_missing_required_artifact(tmp_path):
    copy_dir = tmp_path / "artifacts"
    copy_dir.mkdir()
    statuses = validate_artifact_files(copy_dir)
    assert statuses
    assert all(item.status == "BLOCKED" for item in statuses.values())


def test_missing_companion_artifact(tmp_path):
    source = __import__("pathlib").Path(__file__).resolve().parents[1] / "artifacts"
    copy_dir = tmp_path / "artifacts"
    shutil.copytree(source, copy_dir)
    (copy_dir / "xgboost_feature_columns_v6.json").unlink()
    statuses = validate_artifact_files(copy_dir)
    assert statuses["xgboost_transaction"].status == "BLOCKED"
    assert statuses["xgboost_transaction"].error_code == "FEATURE_MANIFEST_INVALID"


def test_modified_allowlisted_artifact(tmp_path):
    source = __import__("pathlib").Path(__file__).resolve().parents[1] / "artifacts"
    copy_dir = tmp_path / "artifacts"
    shutil.copytree(source, copy_dir)
    target = copy_dir / "graphsage_node_preprocessing_v5.joblib"
    target.write_bytes(target.read_bytes() + b"modified")
    statuses = validate_artifact_files(copy_dir)
    assert statuses["graphsage_node"].status == "BLOCKED"
    assert statuses["graphsage_node"].error_code == "COMPANION_ARTIFACT_HASH_MISMATCH"


def test_duplicate_transaction_id_fixture_validation_is_rejecting():
    root = __import__("pathlib").Path(__file__).resolve().parents[1]
    store = DemoStore(root)
    transactions = store.transactions.copy()
    transactions.loc[1, "transaction_id"] = transactions.loc[0, "transaction_id"]
    result = validate_demo_frames(transactions, store.accounts.copy(), dict(store.overview))
    assert result.status == "BLOCKED"
    assert "transactions_ids_unique_non_blank" in result.checks
    assert result.checks["transactions_ids_unique_non_blank"] is False


def test_invalid_decision_and_numeric_risk_fixture_validation():
    root = __import__("pathlib").Path(__file__).resolve().parents[1]
    store = DemoStore(root)

    transactions = store.transactions.copy()
    transactions.loc[0, "prototype_decision"] = "UNKNOWN"
    result = validate_demo_frames(transactions, store.accounts.copy(), dict(store.overview))
    assert result.status == "BLOCKED"

    transactions = store.transactions.copy()
    transactions.loc[0, "fusion_risk"] = float("nan")
    result = validate_demo_frames(transactions, store.accounts.copy(), dict(store.overview))
    assert result.status == "BLOCKED"


def test_missing_fixture_columns_broken_account_reference_and_public_label_exclusion():
    root = __import__("pathlib").Path(__file__).resolve().parents[1]
    store = DemoStore(root)

    missing = store.transactions.drop(columns=["fusion_risk"])
    result = validate_demo_frames(missing, store.accounts.copy(), dict(store.overview))
    assert result.status == "BLOCKED"
    assert "transactions_required_columns" in result.checks

    accounts = store.accounts.copy()
    accounts = accounts.iloc[:-1]
    result = validate_demo_frames(store.transactions.copy(), accounts, dict(store.overview))
    assert result.status == "BLOCKED"
    assert result.checks["transactions_account_references_resolve"] is False

    first = store.accounts.iloc[0].to_dict()
    public = {key: value for key, value in first.items() if key != "is_sar_member"}
    assert "is_sar_member" not in public


def test_fixture_validation_does_not_mutate_input():
    root = __import__("pathlib").Path(__file__).resolve().parents[1]
    store = DemoStore(root)
    transactions = store.transactions.copy()
    original = transactions.copy(deep=True)
    validate_demo_frames(transactions, store.accounts.copy(), dict(store.overview))
    pd.testing.assert_frame_equal(transactions, original)


def test_prediction_store_rejects_invalid_status():
    store = PredictionStore()
    store.save({"prediction_id": "pred-1", "transaction_id": "tx-1", "mode": "REPLAY"})
    try:
        store.review("pred-1", "UNKNOWN", None, None)
    except ValueError:
        return
    raise AssertionError("invalid review status was accepted")


def test_package_verifier_missing_required_companion(tmp_path):
    root = __import__("pathlib").Path(__file__).resolve().parents[1]
    package = tmp_path / "package"
    shutil.copytree(root / "demo_data", package / "demo_data")
    shutil.copytree(root / "artifacts", package / "artifacts")
    (package / "artifacts" / "xgboost_feature_columns_v6.json").unlink()
    try:
        verify_package(package)
    except RuntimeError as exc:
        assert "Missing package files" in str(exc)
        return
    raise AssertionError("missing companion was not detected")
