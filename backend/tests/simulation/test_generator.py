from backend.simulation.generator import generate_events, make_accounts
from backend.simulation.schemas import SimulationScenario, SimulationStartConfig


def test_generator_is_reproducible_and_chronological():
    config = SimulationStartConfig(
        scenario=SimulationScenario.NORMAL,
        account_count=6,
        transaction_count=20,
        event_interval_seconds=1.0,
        playback_speed=10.0,
        seed=123,
    )
    first = list(generate_events(config, "run-a"))
    second = list(generate_events(config, "run-a"))
    assert [event.transaction_id for event in first] == [event.transaction_id for event in second]
    assert [event.amount for event in first] == [event.amount for event in second]
    timestamps = [event.timestamp for event in first]
    assert timestamps == sorted(timestamps)
    assert len({event.transaction_id for event in first}) == 20
    assert all(event.scenario_annotation == "normal" for event in first)


def test_make_accounts_has_unique_ids_and_finite_deposits():
    accounts = make_accounts("run-a", 12, 42)
    assert accounts.account_id.is_unique
    assert len(accounts) == 12
    assert accounts.initial_deposit.ge(0).all()
