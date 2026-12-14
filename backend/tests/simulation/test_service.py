import time

from backend.simulation.schemas import SimulationScenario, SimulationStartConfig
from backend.simulation.service import SimulationService
from backend.simulation.store import SimulationStore


ROOT = __import__("pathlib").Path(__file__).resolve().parents[2]


def test_small_normal_service_run_executes_models(tmp_path):
    store = SimulationStore(tmp_path / "simulation.sqlite3")
    service = SimulationService(ROOT, store)
    start = service.start(SimulationStartConfig(
        scenario=SimulationScenario.NORMAL,
        account_count=4,
        transaction_count=3,
        event_interval_seconds=0.001,
        playback_speed=100,
        seed=42,
    ))
    assert start["status"] == "RUNNING"
    for _ in range(100):
        status = service.status()
        if status["status"] in {"COMPLETED", "STOPPED", "FAILED"}:
            break
        time.sleep(0.02)
    status = service.status()
    assert status["events_processed"] == 3
    assert status["status"] == "COMPLETED"
    assert status["normalization_available"] is True
    results = service.results()
    assert results["count"] == 3
    assert all(result["model_results"] for result in results["items"])
    assert all(result["fusion"] is not None for result in results["items"])
    assert all(result["guardian_decision"] in {"ALLOW", "VERIFY", "HOLD"} for result in results["items"])


def test_duplicate_rejected_event_does_not_commit(tmp_path):
    store = SimulationStore(tmp_path / "simulation.sqlite3")
    service = SimulationService(ROOT, store)
    service._run_id = "run-direct"
    service._events_remaining = 0
    service.provider.upsert_accounts([
        {"account_id": "a", "initial_deposit": 1000},
        {"account_id": "b", "initial_deposit": 1000},
    ])
    run_id = "run-direct"
    event = __import__("backend.simulation.schemas", fromlist=["SyntheticEvent"]).SyntheticEvent(
        transaction_id="rtfds::duplicate",
        timestamp="2026-01-01T12:00:00Z",
        sender_account_id="a",
        receiver_account_id="b",
        amount=100,
        simulation_seed=42,
        scenario_annotation="normal",
    )
    first = service.process_event(event)
    second = service.process_event(event)
    assert first["processing_error"] is None
    assert "duplicate" in second["processing_error"]
    assert len(service.provider.transactions) == 1


def test_each_required_scenario_processes_with_all_models(tmp_path):
    for scenario in (
        SimulationScenario.NORMAL,
        SimulationScenario.UNUSUAL_AMOUNT,
        SimulationScenario.RAPID_ACTIVITY,
        SimulationScenario.SUSPICIOUS_GRAPH,
        SimulationScenario.MIXED,
    ):
        store = SimulationStore(tmp_path / f"{scenario.value}.sqlite3")
        service = SimulationService(ROOT, store)
        service.start(SimulationStartConfig(
            scenario=scenario,
            account_count=6,
            transaction_count=5,
            event_interval_seconds=0.001,
            playback_speed=100,
            seed=42,
        ))
        for _ in range(100):
            status = service.status()
            if status["status"] in {"COMPLETED", "STOPPED", "FAILED"}:
                break
            time.sleep(0.02)
        status = service.status()
        assert status["events_processed"] == 5
        results = service.results()
        assert results["count"] == 5
        for result in results["items"]:
            assert set(result["model_results"]) == {
                "xgboost_transaction",
                "isolation_forest",
                "extra_trees_account",
                "graphsage_node",
                "graphsage_edge",
            }
