import threading

from backend.simulation.runner import SimulationRunner
from backend.simulation.schemas import SyntheticEvent


def test_runner_preserves_order_and_honors_stop():
    events = [
        SyntheticEvent(
            transaction_id=f"tx-{index}",
            timestamp=f"2026-01-01T00:00:{index:02d}Z",
            sender_account_id="a",
            receiver_account_id="b",
            amount=100,
            simulation_seed=42,
            scenario_annotation="normal",
        )
        for index in range(3)
    ]
    stop_event = threading.Event()
    runner = SimulationRunner(stop_event)
    seen = []
    records = runner.run(
        events,
        lambda event: {"transaction_id": event.transaction_id},
        event_interval_seconds=0,
        playback_speed=1,
        on_result=lambda record: seen.append(record),
    )
    assert [record["transaction_id"] for record in records] == ["tx-0", "tx-1", "tx-2"]
    assert seen == records


def test_runner_stops_before_remaining_events():
    stop_event = threading.Event()
    stop_event.set()
    runner = SimulationRunner(stop_event)
    seen = []
    records = runner.run(
        [
            SyntheticEvent(
                transaction_id="tx-1",
                timestamp="2026-01-01T00:00:00Z",
                sender_account_id="a",
                receiver_account_id="b",
                amount=100,
                simulation_seed=42,
                scenario_annotation="normal",
            )
        ],
        lambda event: {"transaction_id": event.transaction_id},
        event_interval_seconds=0,
        playback_speed=1,
        on_result=lambda record: seen.append(record),
    )
    assert records == []
    assert seen == []
