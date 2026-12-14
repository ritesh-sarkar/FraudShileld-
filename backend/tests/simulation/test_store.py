from backend.simulation.store import SimulationStore


def test_simulation_store_separates_runs_and_results(tmp_path):
    store = SimulationStore(tmp_path / "simulation.sqlite3")
    store.create_run("run-1", "RUNNING", "normal", {"transaction_count": 2}, "2026-01-01T00:00:00Z")
    store.save_result(
        "run-1",
        "tx-1",
        "normal",
        "2026-01-01T00:00:01Z",
        {"fusion": None, "guardian_decision": None},
        None,
        1.25,
    )
    store.update_run("run-1", "COMPLETED", "2026-01-01T00:00:02Z", {"events_recorded": 1})
    run = store.get_run("run-1")
    results = store.list_results("run-1")
    assert run["status"] == "COMPLETED"
    assert run["summary"]["events_recorded"] == 1
    assert results[0]["transaction_id"] == "tx-1"


def test_simulation_store_reset_only_deletes_current_run(tmp_path):
    store = SimulationStore(tmp_path / "simulation.sqlite3")
    store.create_run("run-a", "COMPLETED", "normal", {}, "2026-01-01T00:00:00Z")
    store.create_run("run-b", "COMPLETED", "mixed", {}, "2026-01-01T00:00:01Z")
    store.delete_run("run-a")
    assert store.get_run("run-a") is None
    assert store.get_run("run-b") is not None
