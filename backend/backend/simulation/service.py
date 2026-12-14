from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import threading
import time
import uuid
from typing import Any

import pandas as pd

from backend.app.inference.context import ContextError, ContextSnapshot, LiveInMemoryStateProvider, PredictionEvent, TrustedContextRegistry
from backend.app.inference.normalization import normalizers_from_training
from backend.app.inference.orchestrator import FraudShieldInferenceEngine, InferenceBlocked
from backend.app.services.risk_fusion import fuse_risk
from backend.app.services.transaction_guardian import decide
from backend.simulation.generator import generate_events, make_accounts
from backend.simulation.metrics import summarize_results
from backend.simulation.runner import SimulationRunner
from backend.simulation.schemas import SimulationStartConfig, SimulationStatus
from backend.simulation.store import SimulationStore


class SimulationService:
    def __init__(self, root: Path, store: SimulationStore | None = None) -> None:
        self.root = Path(root)
        self.store = store or SimulationStore(self.root / "backend" / "data" / "simulation.sqlite3")
        self.registry = TrustedContextRegistry()
        rebuilt_dir = self.root / "artifacts" / "rebuilt_v1"
        if rebuilt_dir.is_dir():
            self.engine = FraudShieldInferenceEngine.from_rebuilt_artifacts(rebuilt_dir, self.registry)
        else:
            self.engine = FraudShieldInferenceEngine.from_artifacts(self.root / "artifacts", self.registry)
        self.engine.normalizers = normalizers_from_training(self.root)
        self.provider = LiveInMemoryStateProvider()
        self._lock = threading.RLock()
        self._status = SimulationStatus.IDLE
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._run_id: str | None = None
        self._config: SimulationStartConfig | None = None
        self._records: list[dict[str, Any]] = []
        self._events_processed = 0
        self._events_remaining = 0
        self._started_at: str | None = None
        self._completed_at: str | None = None
        self._error: str | None = None
        self._storage_error: str | None = None

    def status(self) -> dict[str, Any]:
        with self._lock:
            records = list(self._records)
            summary = summarize_results(records)
            return {
                "run_id": self._run_id,
                "status": self._status.value,
                "scenario": self._config.scenario.value if self._config else None,
                "config": self._config.model_dump() if self._config else None,
                "events_processed": self._events_processed,
                "events_remaining": self._events_remaining,
                "started_at": self._started_at,
                "completed_at": self._completed_at,
                "error": self._error,
                "storage_error": self._storage_error,
                "normalization_available": bool(self.engine.normalizers),
                "models": self.engine.readiness(),
                "metrics": summary,
            }

    def start(self, config: SimulationStartConfig) -> dict[str, Any]:
        with self._lock:
            if self._status in {SimulationStatus.RUNNING, SimulationStatus.STOPPING}:
                raise RuntimeError("A simulation is already running")
            run_id = f"rtfds-{uuid.uuid4().hex[:12]}"
            self._run_id = run_id
            self._config = config
            self._status = SimulationStatus.RUNNING
            self._stop_event.clear()
            self._records = []
            self._events_processed = 0
            self._events_remaining = config.transaction_count
            self._started_at = datetime.now(timezone.utc).isoformat()
            self._completed_at = None
            self._error = None
            self._storage_error = None

            self.provider.reset()
            accounts = make_accounts(run_id, config.account_count, config.seed)
            self.provider.upsert_accounts(accounts.to_dict(orient="records"))

            started_at = self._started_at
        try:
            self.store.create_run(
                run_id,
                SimulationStatus.RUNNING.value,
                config.scenario.value,
                config.model_dump(),
                started_at,
            )
        except Exception as exc:
            with self._lock:
                self._storage_error = f"{type(exc).__name__}: {exc}"

        self._thread = threading.Thread(target=self._run, args=(run_id, config), daemon=True)
        self._thread.start()
        return self.status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            if self._status != SimulationStatus.RUNNING:
                raise RuntimeError("No running simulation")
            self._status = SimulationStatus.STOPPING
        self._stop_event.set()
        return self.status()

    def reset(self) -> dict[str, Any]:
        with self._lock:
            if self._status in {SimulationStatus.RUNNING, SimulationStatus.STOPPING}:
                raise RuntimeError("Stop the running simulation before reset")
            run_id = self._run_id
        if run_id:
            try:
                self.store.delete_run(run_id)
            except Exception as exc:
                with self._lock:
                    self._storage_error = f"{type(exc).__name__}: {exc}"
        with self._lock:
            self._run_id = None
            self._config = None
            self._status = SimulationStatus.IDLE
            self._stop_event.clear()
            self._records = []
            self._events_processed = 0
            self._events_remaining = 0
            self._started_at = None
            self._completed_at = None
            self._error = None
            self.provider.reset()
        return self.status()

    def results(self, limit: int = 1000) -> dict[str, Any]:
        bounded = max(1, min(int(limit), 5000))
        with self._lock:
            records = list(self._records)[-bounded:]
        return {
            "run_id": self._run_id,
            "status": self._status.value,
            "count": len(records),
            "items": list(reversed(records)),
            "metrics": summarize_results(list(self._records)),
        }

    def transactions(self, limit: int = 100) -> dict[str, Any]:
        bounded = max(1, min(int(limit), 1000))
        records = self.results(bounded)["items"]
        return {
            "run_id": self._run_id,
            "count": len(records),
            "items": [
                {
                    "transaction_id": record["transaction_id"],
                    "timestamp": record["event_timestamp"],
                    "scenario_annotation": record["scenario_annotation"],
                    "guardian_decision": record["guardian_decision"],
                    "fusion": record["fusion"],
                    "processing_error": record["processing_error"],
                }
                for record in records
            ],
        }

    def process_event(self, event) -> dict[str, Any]:
        started = time.perf_counter()
        processing_error = None
        prediction = None
        model_results = {}

        try:
            if event.transaction_id in self.provider.transactions:
                raise ContextError("duplicate transaction ID")
            prediction_event = PredictionEvent(
                event.transaction_id,
                pd.Timestamp(event.timestamp),
                event.sender_account_id,
                event.receiver_account_id,
                event.amount,
            )
            if event.sender_account_id not in self.provider.accounts:
                raise ContextError("unknown sender account")
            if event.receiver_account_id not in self.provider.accounts:
                raise ContextError("unknown receiver account")

            accounts = pd.DataFrame(list(self.provider.accounts.values()))
            history = pd.DataFrame(list(self.provider.transactions.values()))
            if history.empty:
                history = pd.DataFrame(
                    columns=[
                        "transaction_id",
                        "sender_account_id",
                        "receiver_account_id",
                        "amount",
                        "timestamp",
                        "simulation_seed",
                        "split_role",
                    ]
                )
            snapshot = ContextSnapshot(
                context_id=f"{self._run_id}::{event.transaction_id}",
                accounts=accounts,
                transactions=history,
                simulation_seed=int(event.simulation_seed),
                reference_timestamp=prediction_event.timestamp,
            )
            self.registry.register(snapshot)
            prediction = self.engine.predict(prediction_event, "REPLAY", snapshot.context_id)

            for model_result in prediction["models"]:
                raw = model_result.get("raw_model_score")
                model_results[model_result["model_id"]] = {
                    "executed": model_result["status"] != "BLOCKED",
                    "status": model_result["status"],
                    "raw_model_score": raw,
                    "rank_risk_score": model_result.get("rank_risk_score"),
                    "error_code": model_result.get("error_code"),
                    "latency_ms": None,
                }

            self.provider.insert_event(
                {
                    "transaction_id": event.transaction_id,
                    "timestamp": event.timestamp,
                    "sender_account_id": event.sender_account_id,
                    "receiver_account_id": event.receiver_account_id,
                    "amount": event.amount,
                    "simulation_seed": event.simulation_seed,
                }
            )
        except (InferenceBlocked, ContextError, ValueError, TypeError) as exc:
            processing_error = f"{type(exc).__name__}: {exc}"
        except Exception as exc:
            processing_error = f"{type(exc).__name__}: {exc}"

        elapsed = (time.perf_counter() - started) * 1000.0
        guardian_decision = None
        fusion = None
        if prediction is not None:
            fusion = prediction.get("fusion")
            guardian_decision = prediction["guardian"]["decision"] if prediction.get("guardian") else None

        record = {
            "run_id": self._run_id,
            "transaction_id": event.transaction_id,
            "event_timestamp": event.timestamp,
            "scenario_annotation": event.scenario_annotation,
            "mode": "RTFDS",
            "model_results": model_results,
            "account_risk": self._account_risk(model_results),
            "fusion": fusion,
            "guardian_decision": guardian_decision,
            "prediction_succeeded": prediction is not None and processing_error is None,
            "processing_error": processing_error,
            "latency_ms": round(elapsed, 3),
        }
        with self._lock:
            self._records.append(record)
            self._events_processed += 1
            self._events_remaining = max(0, self._events_remaining - 1)
        try:
            self.store.save_result(
                self._run_id,
                event.transaction_id,
                event.scenario_annotation,
                event.timestamp,
                record,
                processing_error,
                round(elapsed, 3),
            )
        except Exception as exc:
            with self._lock:
                self._storage_error = f"{type(exc).__name__}: {exc}"
        return record

    @staticmethod
    def _account_risk(model_results: dict[str, Any]) -> float | None:
        values = []
        for model_id in ("extra_trees_account", "graphsage_node"):
            result = model_results.get(model_id)
            if result and result.get("raw_model_score") is not None:
                values.append(float(result["raw_model_score"]))
        return max(values) if values else None

    def _run(self, run_id: str, config: SimulationStartConfig) -> None:
        runner = SimulationRunner(self._stop_event)
        try:
            events = generate_events(config, run_id)
            records = runner.run(
                events,
                self.process_event,
                config.event_interval_seconds,
                config.playback_speed,
                lambda _record: None,
            )
            stopped = self._stop_event.is_set()
            completed_at = datetime.now(timezone.utc).isoformat()
            summary = summarize_results(records)
            with self._lock:
                self._status = SimulationStatus.STOPPED if stopped else SimulationStatus.COMPLETED
                self._completed_at = completed_at
            try:
                self.store.update_run(run_id, self._status.value, completed_at, summary)
            except Exception as exc:
                with self._lock:
                    self._storage_error = f"{type(exc).__name__}: {exc}"
        except Exception as exc:
            completed_at = datetime.now(timezone.utc).isoformat()
            with self._lock:
                self._status = SimulationStatus.FAILED
                self._completed_at = completed_at
                self._error = f"{type(exc).__name__}: {exc}"
            try:
                self.store.update_run(run_id, SimulationStatus.FAILED.value, completed_at, {"error": self._error})
            except Exception as storage_exc:
                with self._lock:
                    self._storage_error = f"{type(storage_exc).__name__}: {storage_exc}"
