import numpy as np
import pandas as pd
import pytest

from backend.app.inference.context import ContextError, ContextSnapshot, InMemoryContextProvider, PredictionEvent
from backend.app.inference.normalization import EmpiricalRankNormalizer
from backend.app.schemas import PredictionRequest, PredictionResponse
from backend.app.services.demo_store import DemoStore
from backend.app.services.fixture_validation import validate_demo_frames
from backend.app.services.prediction_store import PredictionStore
from backend.app.services.risk_fusion import fuse_risk


def test_prediction_request_rejects_naive_timestamp():
    with pytest.raises(ValueError):
        PredictionRequest(
            transaction_id="tx-1", timestamp="2026-12-03T12:00:00",
            sender_account_id="a", receiver_account_id="b", amount=1,
            context_id="ctx", mode="REPLAY",
        )


def test_prediction_request_rejects_non_finite_amount():
    with pytest.raises(ValueError):
        PredictionRequest(
            transaction_id="tx-1", timestamp="2026-12-03T12:00:00Z",
            sender_account_id="a", receiver_account_id="b", amount=float("nan"),
            context_id="ctx", mode="REPLAY",
        )


def test_fusion_rejects_invalid_rank():
    with pytest.raises(ValueError):
        fuse_risk(1.1, 0.2, 0.3, 0.4)


def test_normalizer_is_deterministic_and_bounded():
    normalizer = EmpiricalRankNormalizer("xgb", "fixture-v1", (0.1, 0.2, 0.4))
    assert normalizer.normalize(0.2) == normalizer.normalize(0.2)
    assert 0 <= normalizer.normalize(0.3) <= 1


def test_context_rejects_future_history():
    event = PredictionEvent("target", pd.Timestamp("2020-01-02T00:00:00Z"), "a", "b", 1)
    snapshot = ContextSnapshot(
        "ctx",
        pd.DataFrame({"account_id": ["a", "b"], "initial_deposit": [1, 1]}),
        pd.DataFrame({
            "transaction_id": ["future"], "sender_account_id": ["a"], "receiver_account_id": ["b"],
            "amount": [1], "timestamp": ["2020-01-03T00:00:00Z"], "simulation_seed": [1], "split_role": ["test"],
        }),
        1,
    )
    with pytest.raises(ContextError, match="future"):
        snapshot.validate_for(event)


def test_context_provider_does_not_fallback():
    assert InMemoryContextProvider().resolve("missing") is None


def test_demo_fixture_integrity_is_pass():
    store = DemoStore(__import__('pathlib').Path(__file__).resolve().parents[1])
    result = validate_demo_frames(store.transactions.copy(), store.accounts.copy(), dict(store.overview))
    assert result.status == 'PASS', result.errors
    assert result.checks['transactions_account_references_resolve'] is True


def test_demo_fixture_validation_rejects_invalid_decision_without_mutation():
    store = DemoStore(__import__('pathlib').Path(__file__).resolve().parents[1])
    transactions = store.transactions.copy()
    original = transactions.loc[0, 'prototype_decision']
    transactions.loc[0, 'prototype_decision'] = 'UNKNOWN'
    result = validate_demo_frames(transactions, store.accounts.copy(), dict(store.overview))
    assert result.status == 'BLOCKED'
    assert transactions.loc[0, 'prototype_decision'] == 'UNKNOWN'
    assert store.transactions.loc[0, 'prototype_decision'] == original


def test_prediction_store_review_lifecycle_is_explicitly_process_local():
    store = PredictionStore()
    record = store.save({'prediction_id': 'pred-1', 'transaction_id': 'tx-1', 'mode': 'REPLAY'})
    assert record['review']['status'] == 'OPEN'
    reviewed = store.review('pred-1', 'IN_REVIEW', 'analyst', 'Investigate')
    assert reviewed['review']['status'] == 'IN_REVIEW'
    assert reviewed['review']['reviewer'] == 'analyst'
    assert reviewed['transaction_id'] == 'tx-1'
