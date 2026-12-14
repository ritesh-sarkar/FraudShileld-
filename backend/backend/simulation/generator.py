from __future__ import annotations

from datetime import datetime, timedelta, timezone
import random
from typing import Iterator

import pandas as pd

from backend.simulation.schemas import SimulationScenario, SimulationStartConfig, SyntheticEvent


def account_ids(run_id: str, count: int) -> list[str]:
    return [f"rtfds::{run_id}::account-{index}" for index in range(count)]


def make_accounts(run_id: str, count: int, seed: int) -> pd.DataFrame:
    rng = random.Random(seed)
    ids = account_ids(run_id, count)
    return pd.DataFrame(
        {
            "account_id": ids,
            "initial_deposit": [rng.uniform(1_000.0, 100_000.0) for _ in ids],
        }
    )


def generate_events(config: SimulationStartConfig, run_id: str) -> Iterator[SyntheticEvent]:
    rng = random.Random(config.seed)
    accounts = account_ids(run_id, config.account_count)
    start = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)

    if config.scenario == SimulationScenario.NORMAL:
        for index in range(config.transaction_count):
            sender, receiver = rng.sample(accounts, 2)
            timestamp = start + timedelta(seconds=index * config.event_interval_seconds)
            amount = max(10.0, rng.lognormvariate(5.8, 0.55))
            yield SyntheticEvent(
                transaction_id=f"rtfds::{run_id}::normal-{index}",
                timestamp=timestamp.isoformat(),
                sender_account_id=sender,
                receiver_account_id=receiver,
                amount=round(min(amount, 5000.0), 2),
                simulation_seed=config.seed,
                scenario_annotation="normal",
            )
        return

    if config.scenario == SimulationScenario.UNUSUAL_AMOUNT:
        ordinary_count = max(1, config.transaction_count // 3)
        for index in range(config.transaction_count):
            sender, receiver = rng.sample(accounts, 2)
            timestamp = start + timedelta(seconds=index * config.event_interval_seconds)
            amount = (
                rng.uniform(50.0, 1_500.0)
                if index < ordinary_count
                else rng.uniform(50_000.0, 250_000.0)
            )
            yield SyntheticEvent(
                transaction_id=f"rtfds::{run_id}::amount-{index}",
                timestamp=timestamp.isoformat(),
                sender_account_id=sender,
                receiver_account_id=receiver,
                amount=round(amount, 2),
                simulation_seed=config.seed,
                scenario_annotation="unusual_amount" if index >= ordinary_count else "normal",
            )
        return

    if config.scenario == SimulationScenario.RAPID_ACTIVITY:
        sender = accounts[0]
        receiver = accounts[1]
        for index in range(config.transaction_count):
            timestamp = start + timedelta(seconds=index * config.event_interval_seconds)
            amount = rng.uniform(300.0, 1500.0) if index % 5 else rng.uniform(5000.0, 12000.0)
            yield SyntheticEvent(
                transaction_id=f"rtfds::{run_id}::rapid-{index}",
                timestamp=timestamp.isoformat(),
                sender_account_id=sender,
                receiver_account_id=receiver,
                amount=round(amount, 2),
                simulation_seed=config.seed,
                scenario_annotation="rapid_activity",
            )
        return

    if config.scenario == SimulationScenario.SUSPICIOUS_GRAPH:
        central = accounts[0]
        sources = accounts[1 : min(5, len(accounts))]
        destinations = accounts[min(5, len(accounts)) :]
        if not destinations:
            destinations = accounts[:1]
        for index in range(config.transaction_count):
            timestamp = start + timedelta(seconds=index * config.event_interval_seconds)
            if index % 2 == 0:
                sender = rng.choice(sources)
                receiver = central
            else:
                sender = central
                receiver = rng.choice(destinations)
            yield SyntheticEvent(
                transaction_id=f"rtfds::{run_id}::graph-{index}",
                timestamp=timestamp.isoformat(),
                sender_account_id=sender,
                receiver_account_id=receiver,
                amount=round(rng.uniform(5000.0, 50000.0), 2),
                simulation_seed=config.seed,
                scenario_annotation="suspicious_graph",
            )
        return

    for index in range(config.transaction_count):
        timestamp = start + timedelta(seconds=index * config.event_interval_seconds)
        if index % 6 == 0:
            sender = accounts[0]
            receiver = accounts[1]
            amount = rng.uniform(5000.0, 50000.0)
            annotation = "suspicious_graph"
        elif index % 6 == 1:
            sender = accounts[1]
            receiver = accounts[2 % config.account_count]
            amount = rng.uniform(5000.0, 50000.0)
            annotation = "suspicious_graph"
        else:
            sender, receiver = rng.sample(accounts, 2)
            amount = rng.uniform(50.0, 1800.0)
            annotation = "normal"
        yield SyntheticEvent(
            transaction_id=f"rtfds::{run_id}::mixed-{index}",
            timestamp=timestamp.isoformat(),
            sender_account_id=sender,
            receiver_account_id=receiver,
            amount=round(amount, 2),
            simulation_seed=config.seed,
            scenario_annotation=annotation,
        )
