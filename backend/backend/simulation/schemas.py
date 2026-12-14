from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class SimulationScenario(str, Enum):
    NORMAL = "normal"
    UNUSUAL_AMOUNT = "unusual_amount"
    RAPID_ACTIVITY = "rapid_activity"
    SUSPICIOUS_GRAPH = "suspicious_graph"
    MIXED = "mixed"


class SimulationStatus(str, Enum):
    IDLE = "IDLE"
    RUNNING = "RUNNING"
    STOPPING = "STOPPING"
    STOPPED = "STOPPED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class SimulationStartConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario: SimulationScenario = SimulationScenario.NORMAL
    account_count: int = Field(default=20, ge=2, le=100)
    transaction_count: int = Field(default=100, ge=1, le=5000)
    event_interval_seconds: float = Field(default=1.0, ge=0.001, le=3600)
    playback_speed: float = Field(default=1.0, ge=0.1, le=1000)
    seed: int = Field(default=42, ge=0, le=2147483647)


class SyntheticEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transaction_id: str = Field(min_length=1, max_length=256)
    timestamp: str
    sender_account_id: str = Field(min_length=1, max_length=256)
    receiver_account_id: str = Field(min_length=1, max_length=256)
    amount: float = Field(ge=0)
    simulation_seed: int
    split_role: str = "simulation"
    scenario_annotation: str
