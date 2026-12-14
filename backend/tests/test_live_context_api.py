from fastapi.testclient import TestClient
import backend.app.main as main_module
from backend.app.services.sqlite_prediction_store import SQLitePredictionStore
from backend.app.inference.context import SQLiteLiveStateProvider

from backend.app.main import app

WRITE_HEADERS = {"X-FraudShield-Demo-Token": "fraudshield-demo-local"}


def test_live_status_and_initialize_submit_reset(tmp_path, monkeypatch):
    monkeypatch.setattr(main_module, "prediction_store", SQLitePredictionStore(tmp_path / "live-predictions.sqlite3"))
    with TestClient(app) as client:
        before = client.get("/api/live/status")
        assert before.status_code == 200
        assert before.json()["readiness"]["live_context"] == "BLOCKED"

        initialized = client.post("/api/live/initialize", headers=WRITE_HEADERS, json={
            "context_id": "live-audit",
            "simulation_seed": 42,
            "accounts": [
                {"account_id": "live-a", "initial_deposit": 1000},
                {"account_id": "live-b", "initial_deposit": 2000},
            ],
        })
        assert initialized.status_code == 200
        assert initialized.json()["readiness"]["live_context"] == "READY"
        assert initialized.json()["readiness"]["live_inference"] == "READY"
        assert initialized.json()["readiness"]["fusion"] == "READY"
        assert initialized.json()["readiness"]["guardian"] == "READY"

        submitted = client.post("/api/live/submit", headers=WRITE_HEADERS, json={
            "transaction_id": "live-tx-1",
            "timestamp": "2026-01-01T12:00:00Z",
            "sender_account_id": "live-a",
            "receiver_account_id": "live-b",
            "amount": 250,
            "mode": "LIVE",
            "context_id": "live-audit",
        })
        assert submitted.status_code == 200
        body = submitted.json()
        assert body["mode"] == "LIVE"
        assert body["inference_status"] in {"PASS", "PARTIAL"}
        assert body["fusion"] is not None
        assert body["guardian"] is not None

        duplicate = client.post("/api/live/submit", headers=WRITE_HEADERS, json={
            "transaction_id": "live-tx-1",
            "timestamp": "2026-01-01T12:01:00Z",
            "sender_account_id": "live-a",
            "receiver_account_id": "live-b",
            "amount": 250,
            "mode": "LIVE",
            "context_id": "live-audit",
        })
        assert duplicate.status_code == 409

        out_of_order = client.post("/api/live/submit", headers=WRITE_HEADERS, json={
            "transaction_id": "live-tx-2",
            "timestamp": "2025-12-31T12:00:00Z",
            "sender_account_id": "live-a",
            "receiver_account_id": "live-b",
            "amount": 250,
            "mode": "LIVE",
            "context_id": "live-audit",
        })
        assert out_of_order.status_code == 409

        reset = client.post("/api/live/reset", headers=WRITE_HEADERS)
        assert reset.status_code == 200
        assert reset.json()["readiness"]["live_context"] == "BLOCKED"


def test_live_persistence_failure_does_not_commit_context(tmp_path, monkeypatch):
    store = SQLitePredictionStore(tmp_path / "live-persistence-failure.sqlite3")
    monkeypatch.setattr(main_module, "prediction_store", store)

    class FailingStore:
        def save(self, prediction):
            raise RuntimeError("persistence unavailable")

        def list(self, limit=100):
            return []

    monkeypatch.setattr(main_module, "prediction_store", FailingStore())
    with TestClient(app) as client:
        initialized = client.post("/api/live/initialize", headers=WRITE_HEADERS, json={
            "context_id": "live-failure",
            "simulation_seed": 42,
            "accounts": [
                {"account_id": "a", "initial_deposit": 1000},
                {"account_id": "b", "initial_deposit": 2000},
            ],
        })
        assert initialized.status_code == 200

        submitted = client.post("/api/live/submit", headers=WRITE_HEADERS, json={
            "transaction_id": "live-fail-tx",
            "timestamp": "2026-01-01T12:00:00Z",
            "sender_account_id": "a",
            "receiver_account_id": "b",
            "amount": 250,
            "mode": "LIVE",
            "context_id": "live-failure",
        })
        assert submitted.status_code == 503

        status = client.get("/api/live/status")
        assert status.status_code == 200
        assert status.json()["transactions"] == 0
        reset = client.post("/api/live/reset", headers=WRITE_HEADERS)
        assert reset.status_code == 200


def test_sqlite_live_status_initialization_and_restart_over_http(tmp_path, monkeypatch):
    database = tmp_path / "sqlite-live-verification.sqlite3"
    monkeypatch.setenv("FRAUDSHIELD_LIVE_DB", str(database))
    monkeypatch.setattr(main_module, "prediction_store", SQLitePredictionStore(tmp_path / "sqlite-live-predictions.sqlite3"))

    with TestClient(app) as client:
        status = client.get("/api/live/status")
        assert status.status_code == 200
        assert status.json()["accounts"] == 0
        assert status.json()["transactions"] == 0

        initialized = client.post("/api/live/initialize", headers=WRITE_HEADERS, json={
            "context_id": "sqlite-live",
            "simulation_seed": 42,
            "accounts": [
                {"account_id": "a", "initial_deposit": 1000},
                {"account_id": "b", "initial_deposit": 2000},
            ],
        })
        assert initialized.status_code == 200
        assert initialized.json()["accounts"] == 2

        submitted = client.post("/api/live/submit", headers=WRITE_HEADERS, json={
            "transaction_id": "sqlite-tx",
            "timestamp": "2026-01-01T12:00:00Z",
            "sender_account_id": "a",
            "receiver_account_id": "b",
            "amount": 100,
            "mode": "LIVE",
            "context_id": "sqlite-live",
        })
        assert submitted.status_code == 200

    with TestClient(app) as restarted:
        status = restarted.get("/api/live/status")
        assert status.status_code == 200
        assert status.json()["context_id"] == "sqlite-live"
        assert status.json()["accounts"] == 2
        assert status.json()["transactions"] == 1
        duplicate = restarted.post("/api/live/submit", headers=WRITE_HEADERS, json={
            "transaction_id": "sqlite-tx",
            "timestamp": "2026-01-02T12:00:00Z",
            "sender_account_id": "a",
            "receiver_account_id": "b",
            "amount": 100,
            "mode": "LIVE",
            "context_id": "sqlite-live",
        })
        assert duplicate.status_code == 409
