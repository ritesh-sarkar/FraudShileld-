from datetime import timezone

import pandas as pd
import pytest

from backend.app.inference.context import ContextError, ContextSnapshot, LiveInMemoryStateProvider, PredictionEvent


def test_context_rejects_future_and_same_time_rows():
    accounts = pd.DataFrame({"account_id": ["a", "b"], "initial_deposit": [1000.0, 1000.0]})
    for timestamp in ("2026-01-02T00:00:00Z", "2026-01-01T00:00:00Z"):
        snapshot = ContextSnapshot(
            "ctx",
            accounts,
            pd.DataFrame({
                "transaction_id": ["history"],
                "sender_account_id": ["a"],
                "receiver_account_id": ["b"],
                "amount": [100.0],
                "timestamp": [timestamp],
                "simulation_seed": [42],
                "split_role": ["simulation"],
            }),
            42,
        )
        event = PredictionEvent("target", pd.Timestamp("2026-01-01T00:00:00Z"), "a", "b", 10)
        with pytest.raises(ContextError, match="future|same-time"):
            snapshot.validate_for(event)


def test_live_provider_rejects_duplicate_unknown_and_out_of_order_events():
    provider = LiveInMemoryStateProvider()
    provider.upsert_accounts([
        {"account_id": "a", "initial_deposit": 1000},
        {"account_id": "b", "initial_deposit": 1000},
    ])
    provider.insert_event({
        "transaction_id": "tx-1",
        "timestamp": "2026-01-01T00:00:00Z",
        "sender_account_id": "a",
        "receiver_account_id": "b",
        "amount": 100,
        "simulation_seed": 42,
    })
    with pytest.raises(ContextError, match="duplicate"):
        provider.insert_event({
            "transaction_id": "tx-1",
            "timestamp": "2026-01-01T00:01:00Z",
            "sender_account_id": "a",
            "receiver_account_id": "b",
            "amount": 100,
        })
    with pytest.raises(ContextError, match="unknown"):
        provider.insert_event({
            "transaction_id": "tx-2",
            "timestamp": "2026-01-01T00:02:00Z",
            "sender_account_id": "missing",
            "receiver_account_id": "b",
            "amount": 100,
        })
    with pytest.raises(ContextError, match="out of timestamp"):
        provider.insert_event({
            "transaction_id": "tx-3",
            "timestamp": "2025-12-31T23:59:00Z",
            "sender_account_id": "a",
            "receiver_account_id": "b",
            "amount": 100,
        })
