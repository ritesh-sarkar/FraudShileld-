from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import pytest

from backend.app.inference.context import (
    ContextError,
    ContextSnapshot,
    LiveInMemoryStateProvider,
    SQLiteLiveStateProvider,
    PredictionEvent,
    TrustedContextRegistry,
)
from backend.app.services.sqlite_prediction_store import SQLitePredictionStore
from backend.app.inference.normalization import normalizers_from_training


def test_trusted_context_registry_registers_and_resolves():
    accounts = pd.DataFrame({"account_id": ["a", "b"], "initial_deposit": [100.0, 200.0]})
    transactions = pd.DataFrame({
        "transaction_id": ["t1"],
        "timestamp": ["2026-01-01T00:00:00Z"],
        "sender_account_id": ["a"],
        "receiver_account_id": ["b"],
        "amount": [10.0],
        "simulation_seed": [73],
        "split_role": ["train"],
    })
    snapshot = ContextSnapshot("ctx", accounts, transactions, 73)
    registry = TrustedContextRegistry()
    registry.register(snapshot)
    event = PredictionEvent("target", pd.Timestamp("2026-01-02T00:00:00Z"), "a", "b", 1)
    assert registry.resolve_for("ctx", event).context_id == "ctx"


def test_trusted_context_registry_rejects_future_history():
    accounts = pd.DataFrame({"account_id": ["a", "b"], "initial_deposit": [100.0, 200.0]})
    transactions = pd.DataFrame({
        "transaction_id": ["future"],
        "timestamp": ["2026-01-03T00:00:00Z"],
        "sender_account_id": ["a"],
        "receiver_account_id": ["b"],
        "amount": [10.0],
        "simulation_seed": [73],
        "split_role": ["train"],
    })
    snapshot = ContextSnapshot("ctx", accounts, transactions, 73)
    registry = TrustedContextRegistry()
    registry.register(snapshot)
    event = PredictionEvent("target", pd.Timestamp("2026-01-02T00:00:00Z"), "a", "b", 1)
    with pytest.raises(ContextError, match="future"):
        registry.resolve_for("ctx", event)


def test_live_state_provider_duplicate_unknown_and_order_validation():
    provider = LiveInMemoryStateProvider()
    provider.upsert_accounts([
        {"account_id": "a", "initial_deposit": 100},
        {"account_id": "b", "initial_deposit": 200},
    ])
    provider.insert_event({
        "transaction_id": "t1",
        "timestamp": "2026-01-01T00:00:00Z",
        "sender_account_id": "a",
        "receiver_account_id": "b",
        "amount": 10,
        "simulation_seed": 73,
    })
    with pytest.raises(ContextError, match="duplicate"):
        provider.insert_event({
            "transaction_id": "t1",
            "timestamp": "2026-01-02T00:00:00Z",
            "sender_account_id": "a",
            "receiver_account_id": "b",
            "amount": 10,
        })
    with pytest.raises(ContextError, match="out of timestamp"):
        provider.insert_event({
            "transaction_id": "t2",
            "timestamp": "2025-12-31T00:00:00Z",
            "sender_account_id": "a",
            "receiver_account_id": "b",
            "amount": 10,
        })
    with pytest.raises(ContextError, match="unknown"):
        provider.insert_event({
            "transaction_id": "t3",
            "timestamp": "2026-01-03T00:00:00Z",
            "sender_account_id": "missing",
            "receiver_account_id": "b",
            "amount": 10,
        })
    snapshot = provider.snapshot("live")
    assert snapshot.accounts.account_id.tolist() == ["a", "b"]
    provider.reset()
    with pytest.raises(ContextError, match="no accounts"):
        provider.snapshot("live")


def test_sqlite_prediction_store_persists_across_instances(tmp_path: Path):
    database = tmp_path / "predictions.sqlite3"
    first = SQLitePredictionStore(database)
    record = first.save({
        "prediction_id": "pred-1",
        "transaction_id": "tx-1",
        "mode": "REPLAY",
    })
    reviewed = first.review("pred-1", "IN_REVIEW", "analyst", "check")
    assert reviewed["review"]["status"] == "IN_REVIEW"

    second = SQLitePredictionStore(database)
    assert second.get("pred-1")["review"]["status"] == "IN_REVIEW"
    assert second.list(10)[0]["prediction_id"] == "pred-1"


def test_sqlite_prediction_store_rejects_invalid_status(tmp_path: Path):
    store = SQLitePredictionStore(tmp_path / "predictions.sqlite3")
    store.save({"prediction_id": "pred-2", "transaction_id": "tx-2", "mode": "REPLAY"})
    with pytest.raises(ValueError, match="unsupported"):
        store.review("pred-2", "UNKNOWN", None, None)


def test_training_normalization_does_not_fallback_to_demo(tmp_path: Path):
    assert normalizers_from_training(tmp_path) == {}


def test_live_provider_concurrent_duplicate_event_is_single_commit():
    provider = LiveInMemoryStateProvider()
    provider.initialize("ctx", [
        {"account_id": "a", "initial_deposit": 1000},
        {"account_id": "b", "initial_deposit": 2000},
    ])
    event = {
        "transaction_id": "same-tx",
        "timestamp": "2026-01-01T12:00:00Z",
        "sender_account_id": "a",
        "receiver_account_id": "b",
        "amount": 100,
        "simulation_seed": 42,
    }

    def submit(_):
        try:
            return provider.insert_event(event)
        except ContextError as exc:
            return str(exc)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(submit, range(2)))
    assert sum("duplicate" in str(result) for result in results) == 1
    assert list(provider.transactions) == ["same-tx"]


def test_sqlite_live_provider_persists_across_instances(tmp_path: Path):
    database = tmp_path / "live-state.sqlite3"
    first = SQLiteLiveStateProvider(database)
    first.initialize("durable-live", [
        {"account_id": "a", "initial_deposit": 1000},
        {"account_id": "b", "initial_deposit": 2000},
    ], 42)
    first.insert_event({
        "transaction_id": "durable-tx",
        "timestamp": "2026-01-01T12:00:00Z",
        "sender_account_id": "a",
        "receiver_account_id": "b",
        "amount": 100,
        "simulation_seed": 42,
    })

    second = SQLiteLiveStateProvider(database)
    assert second.initialized is True
    assert second.context_id == "durable-live"
    assert "durable-tx" in second.snapshot("durable-live").transactions["transaction_id"].tolist()
    with pytest.raises(ContextError, match="duplicate"):
        second.insert_event({
            "transaction_id": "durable-tx",
            "timestamp": "2026-01-02T12:00:00Z",
            "sender_account_id": "a",
            "receiver_account_id": "b",
            "amount": 100,
        })
