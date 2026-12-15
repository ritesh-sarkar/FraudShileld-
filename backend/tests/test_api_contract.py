from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend.app.inference.context import ContextSnapshot, InMemoryContextProvider
from backend.app.inference.normalization import normalizers_from_demo
from backend.app.inference.orchestrator import FraudShieldInferenceEngine
from backend.app.main import app
from backend.app.schemas import GuardianInput
import backend.app.main as main_module
from backend.app.services.sqlite_prediction_store import SQLitePredictionStore


ROOT = Path(__file__).resolve().parents[1]
WRITE_HEADERS = {"X-FraudShield-Demo-Token": "fraudshield-demo-local"}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(
        main_module,
        "prediction_store",
        SQLitePredictionStore(tmp_path / "test-predictions.sqlite3"),
    )
    with TestClient(app) as test_client:
        yield test_client


def test_guardian_schema_forbids_unknown_fields():
    with pytest.raises(ValueError):
        GuardianInput(xgb_rank_risk=0.1, edge_rank_risk=0.2, account_rank_risk=0.3, anomaly_rank_risk=0.4, extra=1)


def test_app_exposes_model_backed_routes():
    paths = {route.path for route in app.routes}
    assert "/api/predict" in paths
    assert "/api/predict/batch" in paths
    assert "/api/health" in paths


def test_health_overview_models_and_transactions(client):
    health = client.get("/api/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] in {"degraded", "blocked", "ready"}
    assert body["demo_data"]["status"] == "PASS"
    assert body["modes"]["PRECOMPUTED_DEMO"] == "ready"
    assert body["modes"]["REPLAY"] == "blocked_without_registered_context"
    assert body["modes"]["LIVE"] == "registered_not_initialized"

    overview = client.get("/api/overview")
    assert overview.status_code == 200
    assert {"project", "environment", "model_status", "decision_counts"} <= set(overview.json())
    hold_rows = main_module.store.transactions
    expected_hold_amount = hold_rows.loc[
        hold_rows["prototype_decision"].astype(str).str.upper() == "HOLD",
        "amount",
    ].sum()
    assert overview.json()["amount_on_simulated_hold"] == pytest.approx(expected_hold_amount)

    models = client.get("/api/models")
    assert models.status_code == 200
    assert {"models", "runtime_validation", "demo_data"} <= set(models.json())


def test_transaction_filter_search_limit_detail_and_unknown(client):
    listed = client.get("/api/transactions", params={"limit": 5})
    assert listed.status_code == 200
    body = listed.json()
    assert body["mode"] == "PRECOMPUTED_DEMO"
    assert body["count"] == len(body["items"]) <= 5

    first = body["items"][0]
    transaction_id = first["transaction_id"]
    detail = client.get(f"/api/transactions/{transaction_id}")
    assert detail.status_code == 200
    assert detail.json()["mode"] == "PRECOMPUTED_DEMO"
    assert "decision" in detail.json()

    assert client.get("/api/transactions/does-not-exist").status_code == 404
    assert client.get("/api/transactions", params={"decision": "HOLD", "limit": 5}).status_code == 200
    invalid_decision = client.get("/api/transactions", params={"decision": "REJECT"})
    assert invalid_decision.status_code == 200
    assert invalid_decision.json()["items"] == []

    search = client.get("/api/transactions", params={"search": str(transaction_id)[:8], "limit": 5})
    assert search.status_code == 200
    assert search.json()["count"] <= 5
    assert client.get("/api/transactions", params={"limit": 0}).status_code == 422
    assert client.get("/api/transactions", params={"limit": 501}).status_code == 422


def test_account_detail_excludes_sar_member_and_unknown(client):
    listed = client.get("/api/transactions", params={"limit": 1})
    sender = listed.json()["items"][0]["sender_account_id"]
    account = client.get(f"/api/accounts/{sender}")
    assert account.status_code == 200
    assert "is_sar_member" not in account.json()
    assert client.get("/api/accounts/does-not-exist").status_code == 404


@pytest.mark.parametrize(
    ("scores", "expected"),
    [
        ({"xgb_rank_risk": 0.2, "edge_rank_risk": 0.2, "account_rank_risk": 0.2, "anomaly_rank_risk": 0.2}, "ALLOW"),
        ({"xgb_rank_risk": 0.65, "edge_rank_risk": 0.65, "account_rank_risk": 0.65, "anomaly_rank_risk": 0.65}, "VERIFY"),
        ({"xgb_rank_risk": 0.85, "edge_rank_risk": 0.85, "account_rank_risk": 0.85, "anomaly_rank_risk": 0.85}, "HOLD"),
    ],
)
def test_guardian_boundaries(client, scores, expected):
    response = client.post("/api/guardian/evaluate", json=scores)
    assert response.status_code == 200
    body = response.json()
    assert body["guardian"]["decision"] == expected
    assert body["mode"] == "PURE_POLICY_CALCULATOR"
    assert body["fusion"]["weights"] == {
        "xgb_rank_risk": 0.35,
        "edge_rank_risk": 0.25,
        "account_rank_risk": 0.25,
        "anomaly_rank_risk": 0.15,
    }


@pytest.mark.parametrize(
    "payload",
    [
        {"xgb_rank_risk": 0.2, "edge_rank_risk": 0.2, "account_rank_risk": 0.2},
        {"xgb_rank_risk": 0.2, "edge_rank_risk": 0.2, "account_rank_risk": 0.2, "anomaly_rank_risk": 0.2, "extra": 1},
        {"xgb_rank_risk": -0.01, "edge_rank_risk": 0.2, "account_rank_risk": 0.2, "anomaly_rank_risk": 0.2},
        {"xgb_rank_risk": 1.01, "edge_rank_risk": 0.2, "account_rank_risk": 0.2, "anomaly_rank_risk": 0.2},
        {"xgb_rank_risk": "NaN", "edge_rank_risk": 0.2, "account_rank_risk": 0.2, "anomaly_rank_risk": 0.2},
        {"xgb_rank_risk": "Infinity", "edge_rank_risk": 0.2, "account_rank_risk": 0.2, "anomaly_rank_risk": 0.2},
    ],
)
def test_guardian_rejects_invalid_input(client, payload):
    assert client.post("/api/guardian/evaluate", json=payload).status_code == 422


def valid_prediction_body(mode="REPLAY", transaction_id="tx-test"):
    return {
        "transaction_id": transaction_id,
        "timestamp": "2026-12-10T12:00:00Z",
        "sender_account_id": "seed73::A",
        "receiver_account_id": "seed73::B",
        "amount": 100.0,
        "mode": mode,
        "context_id": "missing-context",
    }


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({**valid_prediction_body(), "timestamp": "2026-12-10T12:00:00"}, 422),
        ({**valid_prediction_body(), "amount": -1}, 422),
        ({**valid_prediction_body(), "transaction_id": ""}, 422),
    ],
)
def test_invalid_prediction_request(client, body, status):
    assert client.post("/api/predict", json=body).status_code == status


def test_prediction_modes_blocked_without_context_and_no_fixture_fallback(client):
    replay = client.post("/api/predict", json=valid_prediction_body("REPLAY"))
    assert replay.status_code == 409
    assert replay.json()["detail"]["code"] == "INFERENCE_BLOCKED"

    live = client.post("/api/predict", json=valid_prediction_body("LIVE"))
    assert live.status_code == 409
    assert live.json()["detail"]["code"] == "INFERENCE_BLOCKED"

    demo = client.post("/api/predict", json=valid_prediction_body("PRECOMPUTED_DEMO"))
    assert demo.status_code == 409
    assert "demo" in demo.json()["detail"].lower() or "fixture" in demo.json()["detail"].lower()


def test_batch_preserves_order_and_returns_per_item_errors(client):
    first = valid_prediction_body("REPLAY", "tx-first")
    second = valid_prediction_body("LIVE", "tx-second")
    response = client.post("/api/predict/batch", json={"items": [first, second]})
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 2
    assert [item["transaction_id"] for item in body["items"]] == ["tx-first", "tx-second"]
    assert all(item["status_code"] == 409 for item in body["items"])
    assert all("error" in item for item in body["items"])


def test_reviews_empty_unknown_and_invalid_status(client):
    listed = client.get("/api/predictions")
    assert listed.status_code == 200
    assert listed.json()["persistence"] == "SQLITE_DEMO_ONLY_NO_AUTH"
    assert listed.json()["count"] == 0
    assert listed.json()["items"] == []

    assert client.get("/api/predictions/does-not-exist").status_code == 404
    assert client.post("/api/predictions/does-not-exist/review", headers=WRITE_HEADERS, json={"status": "CLOSED"}).status_code == 404
    assert client.post("/api/predictions/does-not-exist/review", headers=WRITE_HEADERS, json={"status": "UNKNOWN"}).status_code == 422


def test_successful_prediction_contract_with_isolated_trusted_context(monkeypatch, tmp_path, client):
    """Inject a test-only context snapshot and mock only unavailable external state."""
    accounts = pd.DataFrame({
        "account_id": ["seed73::A", "seed73::B"],
        "initial_deposit": [1000.0, 2000.0],
    })
    transactions = pd.DataFrame({
        "transaction_id": ["tx-history"],
        "simulation_seed": [73],
        "timestamp": ["2026-12-10T11:00:00Z"],
        "sender_account_id": ["seed73::A"],
        "receiver_account_id": ["seed73::B"],
        "amount": [50.0],
        "split_role": ["train"],
    })
    snapshot = ContextSnapshot(
        "trusted-test",
        accounts,
        transactions,
        73,
        reference_timestamp=pd.Timestamp("2026-12-10T13:00:00Z"),
    )

    engine = FraudShieldInferenceEngine.from_artifacts(ROOT / "artifacts", InMemoryContextProvider([snapshot]))
    engine.normalizers = normalizers_from_demo(ROOT)
    app.state.engine = engine
    monkeypatch.setattr(main_module, "prediction_store", SQLitePredictionStore(tmp_path / "test-predictions.sqlite3"))
    try:
        body = valid_prediction_body("REPLAY", "tx-success")
        body["context_id"] = "trusted-test"
        body["timestamp"] = "2026-12-10T12:30:00Z"
        response = client.post("/api/predict", json=body)
        assert response.status_code == 200
        payload = response.json()
        assert payload["mode"] == "REPLAY"
        assert payload["policy_mode"] == "SIMULATION_ONLY"
        assert any(result.get("feature_count") is not None for result in payload["models"])
    finally:
        app.state.engine = None


def test_cors_allows_default_frontend_and_rejects_unknown_origin(client):
    allowed = client.options(
        "/api/overview",
        headers={
            "Origin": "http://127.0.0.1:3000",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == "http://127.0.0.1:3000"

    alternative = client.options(
        "/api/overview",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert alternative.status_code == 200

    unauthorized = client.options(
        "/api/overview",
        headers={
            "Origin": "http://evil.example",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert unauthorized.status_code == 400


def test_health_reports_loaded_replay_context(monkeypatch):
    context_file = ROOT / "training_outputs" / "replay_contexts" / "replay_seed11_36419.json"
    assert context_file.is_file()
    monkeypatch.setenv("FRAUDSHIELD_TRUSTED_REPLAY_CONTEXT_FILE", str(context_file))
    with TestClient(app) as replay_client:
        health = replay_client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["modes"]["REPLAY"] == "ready"
        assert health.json()["startup_diagnostics"]["context_status"] == "CONTEXT_READY"


def test_activity_and_notifications_use_demo_fixture(client):
    activity = client.get("/api/activity", params={"range": "24h"})
    assert activity.status_code == 200
    assert activity.json()["mode"] == "PRECOMPUTED_DEMO"
    assert isinstance(activity.json()["series"], list)

    notifications = client.get("/api/notifications", params={"limit": 3})
    assert notifications.status_code == 200
    assert notifications.json()["mode"] == "PRECOMPUTED_DEMO"
    assert notifications.json()["count"] <= 3


def test_account_list_and_detail_use_demo_fixture(client):
    listed = client.get("/api/accounts", params={"limit": 5})
    assert listed.status_code == 200
    body = listed.json()
    assert body["mode"] == "PRECOMPUTED_DEMO"
    assert body["count"] == 5
    account_id = body["items"][0]["account_id"]
    detail = client.get(f"/api/accounts/{account_id}")
    assert detail.status_code == 200
    assert detail.json()["mode"] == "PRECOMPUTED_DEMO"
    assert "is_sar_member" not in detail.json()
    assert isinstance(detail.json()["recent_transactions"], list)


def test_state_write_endpoints_require_local_demo_token(client):
    initialize = client.post("/api/live/initialize", json={
        "context_id": "unauth-live",
        "accounts": [
            {"account_id": "a", "initial_deposit": 100},
        ],
    })
    assert initialize.status_code == 401

    reset = client.post("/api/live/reset")
    assert reset.status_code == 401

    review = client.post("/api/predictions/not-found/review", json={"status": "CLOSED"})
    assert review.status_code == 401
