from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from threading import Lock
from typing import Any


class SimulationStore:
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
                    CREATE TABLE IF NOT EXISTS simulation_runs (
                        run_id TEXT PRIMARY KEY,
                        status TEXT NOT NULL,
                        scenario TEXT NOT NULL,
                        config TEXT NOT NULL,
                        started_at TEXT,
                        completed_at TEXT,
                        summary TEXT
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS simulation_results (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        run_id TEXT NOT NULL,
                        transaction_id TEXT NOT NULL,
                        scenario_annotation TEXT NOT NULL,
                        event_timestamp TEXT NOT NULL,
                        payload TEXT NOT NULL,
                        processing_error TEXT,
                        latency_ms REAL,
                        FOREIGN KEY(run_id) REFERENCES simulation_runs(run_id)
                    )
                    """
                )

    def create_run(self, run_id: str, status: str, scenario: str, config: dict[str, Any], started_at: str) -> None:
        with self._lock:
            with self._connect() as connection:
                connection.execute(
                    "INSERT OR REPLACE INTO simulation_runs(run_id,status,scenario,config,started_at,completed_at,summary) VALUES(?,?,?,?,?,?,?)",
                    (run_id, status, scenario, json.dumps(config), started_at, None, None),
                )

    def update_run(self, run_id: str, status: str, completed_at: str | None = None, summary: dict[str, Any] | None = None) -> None:
        with self._lock:
            with self._connect() as connection:
                connection.execute(
                    "UPDATE simulation_runs SET status=?,completed_at=?,summary=? WHERE run_id=?",
                    (status, completed_at, json.dumps(summary) if summary is not None else None, run_id),
                )

    def save_result(self, run_id: str, transaction_id: str, scenario_annotation: str, event_timestamp: str, payload: dict[str, Any], processing_error: str | None, latency_ms: float | None) -> None:
        with self._lock:
            with self._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO simulation_results(run_id,transaction_id,scenario_annotation,event_timestamp,payload,processing_error,latency_ms)
                    VALUES(?,?,?,?,?,?,?)
                    """,
                    (run_id, transaction_id, scenario_annotation, event_timestamp, json.dumps(payload), processing_error, latency_ms),
                )

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            with self._connect() as connection:
                row = connection.execute("SELECT * FROM simulation_runs WHERE run_id=?", (run_id,)).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["config"] = json.loads(result["config"])
        result["summary"] = json.loads(result["summary"]) if result["summary"] else None
        return result

    def list_runs(self, limit: int = 100) -> list[dict[str, Any]]:
        bounded = max(1, min(int(limit), 100))
        with self._lock:
            with self._connect() as connection:
                rows = connection.execute("SELECT * FROM simulation_runs ORDER BY started_at DESC LIMIT ?", (bounded,)).fetchall()
        output = []
        for row in rows:
            item = dict(row)
            item["config"] = json.loads(item["config"])
            item["summary"] = json.loads(item["summary"]) if item["summary"] else None
            output.append(item)
        return output

    def list_results(self, run_id: str, limit: int = 1000) -> list[dict[str, Any]]:
        bounded = max(1, min(int(limit), 5000))
        with self._lock:
            with self._connect() as connection:
                rows = connection.execute(
                    "SELECT * FROM simulation_results WHERE run_id=? ORDER BY id DESC LIMIT ?",
                    (run_id, bounded),
                ).fetchall()
        output = []
        for row in rows:
            item = dict(row)
            item["payload"] = json.loads(item["payload"])
            output.append(item)
        return list(reversed(output))

    def delete_run(self, run_id: str) -> None:
        with self._lock:
            with self._connect() as connection:
                connection.execute("DELETE FROM simulation_results WHERE run_id=?", (run_id,))
                connection.execute("DELETE FROM simulation_runs WHERE run_id=?", (run_id,))
