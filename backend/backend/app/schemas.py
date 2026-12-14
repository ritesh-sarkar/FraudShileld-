"""Public API contracts for demo and model-backed inference."""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any
import math

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ServingMode(str, Enum):
    PRECOMPUTED_DEMO = "PRECOMPUTED_DEMO"
    REPLAY = "REPLAY"
    LIVE = "LIVE"


class InferenceStatus(str, Enum):
    PASS = "PASS"
    PARTIAL = "PARTIAL"
    BLOCKED = "BLOCKED"


class ModelStatus(str, Enum):
    PASS = "PASS"
    PARTIAL = "PARTIAL"
    BLOCKED = "BLOCKED"


class PredictionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transaction_id: str = Field(min_length=1, max_length=256)
    timestamp: datetime
    sender_account_id: str = Field(min_length=1, max_length=256)
    receiver_account_id: str = Field(min_length=1, max_length=256)
    amount: float = Field(ge=0)
    mode: ServingMode = ServingMode.REPLAY
    context_id: str = Field(min_length=1, max_length=256)

    @field_validator("transaction_id", "sender_account_id", "receiver_account_id", "context_id")
    @classmethod
    def non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value

    @field_validator("timestamp")
    @classmethod
    def timezone_required(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timestamp must include a timezone")
        return value

    @field_validator("amount")
    @classmethod
    def finite_amount(cls, value: float) -> float:
        if not math.isfinite(value) or value < 0:
            raise ValueError("amount must be finite and non-negative")
        return value


class BatchPredictionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[PredictionRequest] = Field(min_length=1, max_length=100)


class ModelResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model_id: str
    status: ModelStatus
    raw_model_score: float | None = None
    rank_risk_score: float | None = None
    feature_count: int | None = Field(default=None, ge=0)
    error_code: str | None = None
    message: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class PredictionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prediction_id: str
    transaction_id: str
    mode: ServingMode
    context_id: str
    context_status: str
    inference_status: InferenceStatus
    models: list[ModelResult]
    fusion: dict[str, Any] | None = None
    guardian: dict[str, Any] | None = None
    reasons: list[dict[str, Any]] = Field(default_factory=list)
    model_versions: dict[str, str] = Field(default_factory=dict)
    feature_schema_version: str = "transaction_v6/account_v5/anomaly_v1"
    policy_mode: str = "SIMULATION_ONLY"
    disclaimer: str = "Synthetic AMLSim proxy data; relative risk only; simulation-only policy."
    timing_ms: float | None = None


class ReviewUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str = Field(pattern="^(OPEN|IN_REVIEW|ESCALATED|CLOSED)$")
    reviewer: str | None = Field(default=None, max_length=256)
    notes: str | None = Field(default=None, max_length=4000)


class HealthResponse(BaseModel):
    status: str
    environment: str
    data_source: str
    modes: dict[str, str]
    models: list[dict[str, Any]]
    demo_data: dict[str, Any] = Field(default_factory=dict)
    feature_schema_version: str
    startup_diagnostics: dict[str, Any] = Field(default_factory=dict)
    normalization: dict[str, Any] = Field(default_factory=dict)


class LiveAccountInit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_id: str = Field(min_length=1, max_length=256)
    initial_deposit: float = Field(ge=0)

    @field_validator("account_id")
    @classmethod
    def live_account_id_non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("account_id must not be blank")
        return value

    @field_validator("initial_deposit")
    @classmethod
    def live_deposit_finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("initial_deposit must be finite")
        return value


class LiveInitializeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    context_id: str = Field(min_length=1, max_length=256)
    simulation_seed: int = Field(default=42, ge=0)
    accounts: list[LiveAccountInit] = Field(min_length=1, max_length=100)


class GuardianInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    xgb_rank_risk: float = Field(ge=0, le=1)
    edge_rank_risk: float = Field(ge=0, le=1)
    account_rank_risk: float = Field(ge=0, le=1)
    anomaly_rank_risk: float = Field(ge=0, le=1)

    @field_validator("xgb_rank_risk", "edge_rank_risk", "account_rank_risk", "anomaly_rank_risk")
    @classmethod
    def finite_score(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("score must be finite")
        return value
