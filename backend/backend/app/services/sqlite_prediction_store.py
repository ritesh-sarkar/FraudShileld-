"""SQLite-backed prototype prediction and review repository."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
import sqlite3
from pathlib import Path
from threading import Lock
from typing import Any


VALID_STATUSES = {"OPEN", "IN_REVIEW", "ESCALATED", "CLOSED"}


class SQLitePredictionStore:
    def __init__(self, database_path: str | Path) -> None:
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = Lock()
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.database_path), timeout=5)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        with self._lock:
            with self._connect() as connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS predictions (
                        prediction_id TEXT PRIMARY KEY,
                        transaction_id TEXT NOT NULL,
                        mode TEXT NOT NULL,
                        payload TEXT NOT NULL,
                        review_status TEXT NOT NULL,
                        reviewer TEXT,
                        notes TEXT,
                        updated_at TEXT NOT NULL
                    )
                    """
                )

    @staticmethod
    def _updated_at() -> str:
        return datetime.now(timezone.utc).isoformat()

    def save(self, prediction: dict[str, Any]) -> dict[str, Any]:
        record = deepcopy(prediction)
        now = self._updated_at()
        record.setdefault("review", {
            "status": "OPEN",
            "reviewer": None,
            "notes": None,
            "updated_at": now,
        })
        with self._lock:
            with self._connect() as connection:
                connection.execute(
                    """
                    INSERT OR REPLACE INTO predictions
                    (prediction_id, transaction_id, mode, payload, review_status, reviewer, notes, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(record["prediction_id"]),
                        str(record["transaction_id"]),
                        str(record["mode"]),
                        json.dumps(record),
                        "OPEN",
                        None,
                        None,
                        now,
                    ),
                )
        return deepcopy(record)

    def get(self, prediction_id: str) -> dict[str, Any] | None:
        with self._lock:
            with self._connect() as connection:
                row = connection.execute(
                    "SELECT payload FROM predictions WHERE prediction_id = ?",
                    (str(prediction_id),),
                ).fetchone()
        return json.loads(row["payload"]) if row else None

    def list(self, limit: int = 100) -> list[dict[str, Any]]:
        bounded = max(1, min(int(limit), 100))
        with self._lock:
            with self._connect() as connection:
                rows = connection.execute(
                    "SELECT payload FROM predictions ORDER BY updated_at DESC LIMIT ?",
                    (bounded,),
                ).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def review(self, prediction_id: str, status: str, reviewer: str | None, notes: str | None) -> dict[str, Any] | None:
        if status not in VALID_STATUSES:
            raise ValueError("unsupported prediction review status")
        record = self.get(prediction_id)
        if record is None:
            return None
        now = self._updated_at()
        record["review"] = {
            "status": status,
            "reviewer": reviewer,
            "notes": notes,
            "updated_at": now,
        }
        with self._lock:
            with self._connect() as connection:
                connection.execute(
                    """
                    UPDATE predictions
                    SET payload = ?, review_status = ?, reviewer = ?, notes = ?, updated_at = ?
                    WHERE prediction_id = ?
                    """,
                    (json.dumps(record), status, reviewer, notes, now, str(prediction_id)),
                )
        return deepcopy(record)
