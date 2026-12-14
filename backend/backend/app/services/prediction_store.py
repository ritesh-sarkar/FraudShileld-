"""Small process-local prediction/review repository.

This is deliberately an explicit prototype boundary. It provides a useful
frontend review flow without pretending to be durable persistence. A deployment
must replace it with an authenticated database-backed repository before use
outside a local demonstration.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any


class PredictionStore:
    def __init__(self) -> None:
        self._records: dict[str, dict[str, Any]] = {}

    def save(self, prediction: dict[str, Any]) -> dict[str, Any]:
        record = deepcopy(prediction)
        record.setdefault("review", {
            "status": "OPEN",
            "reviewer": None,
            "notes": None,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
        self._records[str(record["prediction_id"])] = record
        return deepcopy(record)

    def get(self, prediction_id: str) -> dict[str, Any] | None:
        record = self._records.get(str(prediction_id))
        return deepcopy(record) if record is not None else None

    def list(self, limit: int = 100) -> list[dict[str, Any]]:
        records = list(self._records.values())[-max(1, min(int(limit), 100)):]
        return deepcopy(list(reversed(records)))

    def review(self, prediction_id: str, status: str, reviewer: str | None, notes: str | None) -> dict[str, Any] | None:
        if status not in {"OPEN", "IN_REVIEW", "ESCALATED", "CLOSED"}:
            raise ValueError("unsupported prediction review status")
        record = self._records.get(str(prediction_id))
        if record is None:
            return None
        record["review"] = {
            "status": status,
            "reviewer": reviewer,
            "notes": notes,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        return deepcopy(record)
