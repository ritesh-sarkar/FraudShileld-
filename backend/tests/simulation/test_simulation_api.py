from fastapi.testclient import TestClient

from backend.app.main import app
from backend.simulation.schemas import SimulationScenario, SimulationStartConfig


def test_simulation_api_rejects_zero_transactions():
    with TestClient(app) as client:
        response = client.post("/api/simulation/start", json={
            "scenario": "normal",
            "account_count": 4,
            "transaction_count": 0,
            "event_interval_seconds": 0.001,
            "playback_speed": 100,
            "seed": 42,
        })
        assert response.status_code == 422


def test_simulation_api_start_status_stop_reset(tmp_path):
    from backend.simulation.service import SimulationService
    from backend.simulation.store import SimulationStore

    store = SimulationStore(tmp_path / "api-simulation.sqlite3")
    service = SimulationService(
        __import__("pathlib").Path(__file__).resolve().parents[2],
        store,
    )
    with TestClient(app) as client:
        app.state.simulation_service = service
        started = client.post("/api/simulation/start", json={
            "scenario": "normal",
            "account_count": 4,
            "transaction_count": 20,
            "event_interval_seconds": 1,
            "playback_speed": 100,
            "seed": 42,
        })
        assert started.status_code == 200
        status = client.get("/api/simulation/status")
        assert status.status_code == 200
        assert status.json()["status"] in {"RUNNING", "COMPLETED"}
        stopped = client.post("/api/simulation/stop")
        assert stopped.status_code == 200
        reset = client.post("/api/simulation/reset")
        if reset.status_code == 409:
            # Stop is asynchronous; wait briefly for the runner to finish.
            import time
            for _ in range(20):
                time.sleep(0.05)
                current = client.get("/api/simulation/status").json()
                if current["status"] in {"STOPPED", "COMPLETED", "FAILED"}:
                    break
            reset = client.post("/api/simulation/reset")
        assert reset.status_code == 200
        assert reset.json()["status"] == "IDLE"
