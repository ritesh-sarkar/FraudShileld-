from __future__ import annotations

import threading
import time
from typing import Callable, Iterable

from backend.simulation.schemas import SyntheticEvent


class SimulationRunner:
    def __init__(self, stop_event: threading.Event) -> None:
        self.stop_event = stop_event

    def run(
        self,
        events: Iterable[SyntheticEvent],
        process_event: Callable[[SyntheticEvent], dict],
        event_interval_seconds: float,
        playback_speed: float,
        on_result: Callable[[dict], None],
    ) -> list[dict]:
        records = []
        sleep_seconds = max(0.0, event_interval_seconds / playback_speed)
        for event in events:
            if self.stop_event.is_set():
                break
            record = process_event(event)
            records.append(record)
            on_result(record)
            if sleep_seconds > 0:
                time.sleep(sleep_seconds)
        return records
