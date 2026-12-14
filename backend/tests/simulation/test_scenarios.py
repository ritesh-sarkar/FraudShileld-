from backend.simulation.generator import generate_events
from backend.simulation.schemas import SimulationScenario, SimulationStartConfig


def test_all_required_scenarios_generate_events():
    for scenario in (
        SimulationScenario.NORMAL,
        SimulationScenario.UNUSUAL_AMOUNT,
        SimulationScenario.RAPID_ACTIVITY,
        SimulationScenario.SUSPICIOUS_GRAPH,
        SimulationScenario.MIXED,
    ):
        events = list(generate_events(
            SimulationStartConfig(
                scenario=scenario,
                account_count=8,
                transaction_count=12,
                event_interval_seconds=1,
                seed=42,
            ),
            f"test-{scenario.value}",
        ))
        assert len(events) == 12
        assert all(event.sender_account_id != event.receiver_account_id for event in events)
        assert all(event.scenario_annotation for event in events)


def test_unusual_amount_splits_normal_and_injected_annotation():
    events = list(generate_events(
        SimulationStartConfig(
            scenario=SimulationScenario.UNUSUAL_AMOUNT,
            account_count=8,
            transaction_count=12,
            event_interval_seconds=1,
        ),
        "test-amount",
    ))
    annotations = [event.scenario_annotation for event in events]
    assert "normal" in annotations
    assert "unusual_amount" in annotations
