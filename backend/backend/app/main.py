"""FraudShield API with explicit demo and model-backed serving boundaries."""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
import os
import logging
import json

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware

from backend.app.inference.artifact_validation import validate_artifact_files
from backend.app.inference.context import ContextError, LiveInMemoryStateProvider, SQLiteLiveStateProvider, PredictionEvent, TrustedContextRegistry, load_trusted_replay_context_file
from backend.app.inference.orchestrator import FraudShieldInferenceEngine, InferenceBlocked
from backend.app.inference.normalization import normalization_readiness, normalizers_from_training
from backend.app.schemas import (
    BatchPredictionRequest,
    GuardianInput,
    HealthResponse,
    LiveInitializeRequest,
    PredictionRequest,
    PredictionResponse,
    ReviewUpdate,
    ServingMode,
)
from backend.app.services.demo_store import DemoStore
from backend.app.services.prediction_store import PredictionStore
from backend.app.services.sqlite_prediction_store import SQLitePredictionStore
from backend.app.services.risk_fusion import fuse_validated_risk
from backend.app.services.transaction_guardian import decide
from backend.app.services.explainability import build_reasons
from backend.simulation.schemas import SimulationStartConfig
from backend.simulation.service import SimulationService

ROOT = Path(__file__).resolve().parents[2]
LOGGER = logging.getLogger("fraudshield.startup")
store = DemoStore(ROOT)
prediction_db = os.getenv("FRAUDSHIELD_PREDICTION_DB")
prediction_store = SQLitePredictionStore(prediction_db or (ROOT / "backend" / "data" / "predictions.sqlite3"))
ARTIFACT_DIR = ROOT / "artifacts"
REBUILT_ARTIFACT_DIR = ARTIFACT_DIR / "rebuilt_v1"
FEATURE_SCHEMA_VERSION = "transaction_v6/account_v5/anomaly_v1"


def _cors_origins() -> list[str]:
    raw = os.getenv(
        "FRAUDSHIELD_CORS_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173",
    )
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def _require_demo_write_guard(
    x_fraudshield_demo_token: str | None = Header(default=None, alias="X-FraudShield-Demo-Token"),
) -> None:
    configured = os.getenv("FRAUDSHIELD_WRITE_TOKEN", "fraudshield-demo-local")
    if x_fraudshield_demo_token != configured:
        raise HTTPException(
            status_code=401,
            detail={
                "code": "WRITE_TOKEN_REQUIRED",
                "message": "A local FraudShield demo write token is required.",
            },
        )


def _exception_code(exc: Exception) -> str:
    if isinstance(exc, FileNotFoundError):
        return "ARTIFACT_MISSING"
    message = str(exc).upper()
    if "HASH" in message:
        return "ARTIFACT_INTEGRITY_FAILURE"
    if isinstance(exc, ImportError) or isinstance(exc, ModuleNotFoundError):
        return "DEPENDENCY_FAILURE"
    if isinstance(exc, (ValueError, TypeError)):
        return "DESERIALIZATION_FAILURE"
    return "MODEL_INITIALIZATION_FAILURE"


def _load_engine(application: FastAPI) -> FraudShieldInferenceEngine | None:
    # No context is registered by the demo package.  This is intentional:
    # accepting a transaction without complete causal state would fabricate
    # features.  A deployment can inject a trusted ContextProvider here.
    try:
        registry = TrustedContextRegistry()
        replay_context_file = os.getenv("FRAUDSHIELD_TRUSTED_REPLAY_CONTEXT_FILE")
        if replay_context_file:
            replay_snapshot = load_trusted_replay_context_file(
                Path(replay_context_file),
                ROOT / "FraudShield_Training_Evidence",
            )
            registry.register(replay_snapshot)
        live_db = os.getenv("FRAUDSHIELD_LIVE_DB")
        live_provider = (
            SQLiteLiveStateProvider(live_db)
            if live_db
            else LiveInMemoryStateProvider()
        )
        registry.bind_live_provider(live_provider)
        application.state.context_registry = registry
        application.state.live_provider = live_provider
        if (
            REBUILT_ARTIFACT_DIR.is_dir()
            and (ROOT / "training_outputs" / "normalization" / "normalizers.json").is_file()
        ):
            engine = FraudShieldInferenceEngine.from_rebuilt_artifacts(REBUILT_ARTIFACT_DIR, registry)
        else:
            engine = FraudShieldInferenceEngine.from_artifacts(ARTIFACT_DIR, registry)
        application.state.engine_load_diagnostics = {
            "status": "PARTIAL",
            "error_code": None,
            "context_status": "CONTEXT_READY" if replay_context_file else "CONTEXT_UNAVAILABLE",
            "normalization_status": "PENDING",
            "message": "Engine components initialized; trusted replay context is unavailable.",
            "models": engine.readiness(),
        }
        try:
            engine.normalizers = normalizers_from_training(ROOT)
            application.state.engine_load_diagnostics["normalization_status"] = (
                "AVAILABLE" if engine.normalizers else "NORMALIZATION_UNAVAILABLE"
            )
        except Exception as exc:
            engine.normalizers = {}
            code = _exception_code(exc)
            LOGGER.exception("Normalization initialization failed")
            application.state.engine_load_diagnostics["normalization_status"] = "NORMALIZATION_UNAVAILABLE"
            application.state.engine_load_diagnostics["normalization_error"] = {
                "error_code": code,
                "exception_type": type(exc).__name__,
            }
        return engine
    except Exception as exc:
        code = _exception_code(exc)
        LOGGER.exception("Inference engine initialization failed")
        application.state.engine_load_diagnostics = {
            "status": "BLOCKED",
            "error_code": code,
            "context_status": "CONTEXT_UNAVAILABLE",
            "normalization_status": "NORMALIZATION_UNAVAILABLE",
            "models": [],
            "exception_type": type(exc).__name__,
        }
        return None


@asynccontextmanager
async def lifespan(application: FastAPI):
    application.state.artifact_status = validate_artifact_files(ARTIFACT_DIR)
    application.state.engine_load_diagnostics = None
    application.state.engine = _load_engine(application)
    application.state.simulation_service = SimulationService(ROOT)
    yield


app = FastAPI(
    title="FraudShield API",
    version="0.2.0",
    description="Synthetic AMLSim demo and explicitly bounded replay inference; not production banking integration.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Accept", "X-FraudShield-Demo-Token"],
)


def _artifact_status_payload(application: FastAPI) -> list[dict[str, Any]]:
    statuses = getattr(application.state, "artifact_status", None)
    if statuses is None:
        statuses = validate_artifact_files(ARTIFACT_DIR)
    runtime = getattr(application.state, "engine", None)
    runtime_by_id = {item["model_id"]: item for item in runtime.readiness()} if runtime else {}
    output = []
    for model_id, result in statuses.items():
        row = result.as_dict()
        if model_id in runtime_by_id:
            row.update(runtime_by_id[model_id])
        output.append(row)
    return output


@app.get("/api/health", response_model=HealthResponse)
def health(request: Request):
    statuses = _artifact_status_payload(request.app)
    runtime = getattr(request.app.state, "engine", None)
    blocked = [item for item in statuses if item.get("status") == "BLOCKED"]
    incomplete = [item for item in statuses if item.get("status") != "PASS"]
    demo_validation = store.fixture_validation.as_dict()
    status = "blocked" if demo_validation["status"] == "BLOCKED" or len(blocked) == len(statuses) else ("degraded" if incomplete or not runtime else "ready")
    startup_diagnostics = getattr(request.app.state, "engine_load_diagnostics", None) or {}
    normalization = normalization_readiness(ROOT)
    live_provider = getattr(request.app.state, "live_provider", None)
    live_initialized = bool(live_provider and live_provider.initialized)
    live_status = "ready" if live_initialized else "registered_not_initialized"
    registry = getattr(request.app.state, "context_registry", None)
    replay_context_ids = registry.registered_ids() if registry is not None and hasattr(registry, "registered_ids") else ()
    replay_status = "ready" if replay_context_ids else "blocked_without_registered_context"
    return {
        "status": status,
        "environment": "PROTOTYPE",
        "data_source": "precomputed AMLSim held-out test predictions for demo routes",
        "modes": {
            "PRECOMPUTED_DEMO": "ready" if demo_validation["status"] == "PASS" else "blocked_invalid_demo_data",
            "REPLAY": replay_status,
            "LIVE": live_status,
        },
        "models": statuses,
        "demo_data": demo_validation,
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "startup_diagnostics": startup_diagnostics,
        "normalization": normalization.as_dict(),
    }


@app.get("/api/overview")
def overview():
    return {
        **store.overview,
        "amount_on_simulated_hold": store.amount_on_simulated_hold,
    }


@app.get("/api/activity")
def activity(range: str = Query("24h", pattern="^(24h|7d|30d)$")):
    return {
        "range": range,
        "mode": "PRECOMPUTED_DEMO",
        "series": store.get_activity(range),
        "isPrototypeData": True,
    }


@app.get("/api/notifications")
def notifications(limit: int = Query(20, ge=1, le=100)):
    return {
        "count": len(store.get_notifications(limit)),
        "items": store.get_notifications(limit),
        "mode": "PRECOMPUTED_DEMO",
    }


@app.get("/api/models")
def models(request: Request):
    runtime_registry = REBUILT_ARTIFACT_DIR / "runtime_model_registry.json"
    runtime_registry_payload = {}
    if runtime_registry.is_file():
        try:
            runtime_registry_payload = json.loads(runtime_registry.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            runtime_registry_payload = {"status": "INVALID", "models": {}}
    return {
        "models": store.overview["model_status"],
        "runtime_validation": _artifact_status_payload(request.app),
        "runtime_registry": runtime_registry_payload,
        "demo_data": store.fixture_validation.as_dict(),
    }


@app.get("/api/transactions")
def transactions(decision: str | None = None, search: str | None = None, limit: int = Query(100, ge=1, le=500)):
    items = store.get_transactions(decision, search, limit)
    return {"count": len(items), "items": items, "mode": "PRECOMPUTED_DEMO"}


@app.get("/api/transactions/{transaction_id}")
def transaction_detail(transaction_id: str):
    row = store.get_transaction(transaction_id)
    if row is None:
        raise HTTPException(404, "Transaction not found in demo set")
    parts = {
        "xgb_rank_risk": row["xgb_rank_risk"],
        "edge_rank_risk": row["edge_rank_risk"],
        "account_rank_risk": row["account_rank_risk"],
        "anomaly_rank_risk": row["anomaly_rank_risk"],
    }
    return {
        "transaction": row,
        "mode": "PRECOMPUTED_DEMO",
        "reasons": build_reasons(parts),
        "decision": decide(row["fusion_risk"]),
    }


@app.get("/api/accounts/{account_id}")
def account_detail(account_id: str):
    row = store.get_account(account_id)
    if row is None:
        raise HTTPException(404, "Account not found in demo set")
    safe = {key: value for key, value in row.items() if key != "is_sar_member"}
    safe["recent_transactions"] = store.get_account_history(account_id, limit=20)
    safe["transaction_history_count"] = len(store.get_account_history(account_id, limit=500))
    safe["mode"] = "PRECOMPUTED_DEMO"
    return safe


@app.get("/api/accounts")
def account_list(search: str | None = None, limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
    return {
        "mode": "PRECOMPUTED_DEMO",
        **store.list_accounts(search=search, limit=limit, offset=offset),
    }


@app.post("/api/guardian/evaluate")
def evaluate(payload: GuardianInput):
    fused = fuse_validated_risk({
        "xgb_rank_risk": payload.xgb_rank_risk,
        "edge_rank_risk": payload.edge_rank_risk,
        "account_rank_risk": payload.account_rank_risk,
        "anomaly_rank_risk": payload.anomaly_rank_risk,
    })
    action = decide(fused["fusion_risk"])
    return {"fusion": fused, "guardian": action, "reasons": build_reasons(fused["component_scores"]), "mode": "PURE_POLICY_CALCULATOR"}


def _predict_one(request: PredictionRequest, application: FastAPI) -> dict[str, Any]:
    if request.mode == ServingMode.PRECOMPUTED_DEMO:
        raise HTTPException(409, "PRECOMPUTED_DEMO is available through read-only demo routes, not /api/predict")
    engine = getattr(application.state, "engine", None)
    if engine is None:
        raise HTTPException(503, "Model inference engine is unavailable")
    event = PredictionEvent(
        transaction_id=request.transaction_id,
        timestamp=request.timestamp,
        sender_account_id=request.sender_account_id,
        receiver_account_id=request.receiver_account_id,
        amount=request.amount,
    )
    try:
        if request.mode.value == "LIVE":
            live_provider = getattr(application.state, "live_provider", None)
            if live_provider is None or not live_provider.initialized:
                raise InferenceBlocked("LIVE context is not initialized")
            if live_provider.context_id != request.context_id:
                raise InferenceBlocked("LIVE context_id is not the initialized trusted context")
            live_event = {
                "transaction_id": request.transaction_id,
                "timestamp": request.timestamp,
                "sender_account_id": request.sender_account_id,
                "receiver_account_id": request.receiver_account_id,
                "amount": request.amount,
                "simulation_seed": live_provider.simulation_seed,
            }
            with live_provider.lock():
                try:
                    live_provider.validate_event(live_event)
                except ContextError as exc:
                    raise InferenceBlocked(str(exc)) from exc
                prediction = engine.predict(event, request.mode.value, request.context_id)
                prediction_store.save(prediction)
                try:
                    live_provider.insert_event(live_event)
                except ContextError as exc:
                    raise InferenceBlocked(str(exc)) from exc
            return prediction
        prediction = engine.predict(event, request.mode.value, request.context_id)
        prediction_store.save(prediction)
        return prediction
    except InferenceBlocked as exc:
        raise HTTPException(status_code=409, detail={"code": "INFERENCE_BLOCKED", "message": str(exc)}) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail={"code": "INFERENCE_FAILED", "message": str(exc)}) from exc


@app.post("/api/predict", response_model=PredictionResponse)
def predict(payload: PredictionRequest, request: Request):
    return _predict_one(payload, request.app)


@app.post("/api/predict/batch")
def predict_batch(payload: BatchPredictionRequest, request: Request):
    # Keep one-row semantics and input ordering.  A blocked row is represented
    # as an error rather than falling back to a demo fixture.
    results = []
    for item in payload.items:
        try:
            results.append(_predict_one(item, request.app))
        except HTTPException as exc:
            results.append({"transaction_id": item.transaction_id, "status_code": exc.status_code, "error": exc.detail})
    return {"mode": "REPLAY_OR_LIVE", "count": len(results), "items": results}


@app.get("/api/predictions")
def predictions(limit: int = Query(100, ge=1, le=100)):
    """List process-local model-backed predictions for the prototype review UI."""
    return {"count": len(prediction_store.list(limit)), "items": prediction_store.list(limit), "persistence": "SQLITE_DEMO_ONLY_NO_AUTH"}


@app.get("/api/predictions/{prediction_id}")
def prediction_detail(prediction_id: str):
    record = prediction_store.get(prediction_id)
    if record is None:
        raise HTTPException(404, "Prediction not found in process-local review store")
    return record


@app.post("/api/predictions/{prediction_id}/review")
def update_prediction_review(
    prediction_id: str,
    payload: ReviewUpdate,
    _write_guard: None = Depends(_require_demo_write_guard),
):
    record = prediction_store.review(prediction_id, payload.status, payload.reviewer, payload.notes)
    if record is None:
        raise HTTPException(404, "Prediction not found in process-local review store")
    return {"prediction": record, "persistence": "SQLITE_DEMO_ONLY_NO_AUTH"}


@app.post("/api/simulation/start")
def simulation_start(payload: SimulationStartConfig, request: Request):
    service = getattr(request.app.state, "simulation_service", None)
    if service is None:
        raise HTTPException(503, "Simulation service is unavailable")
    try:
        return service.start(payload)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, f"Simulation could not start: {type(exc).__name__}") from exc


@app.get("/api/simulation/status")
def simulation_status(request: Request):
    service = getattr(request.app.state, "simulation_service", None)
    if service is None:
        raise HTTPException(503, "Simulation service is unavailable")
    return service.status()


@app.get("/api/simulation/results")
def simulation_results(request: Request, limit: int = Query(1000, ge=1, le=5000)):
    service = getattr(request.app.state, "simulation_service", None)
    if service is None:
        raise HTTPException(503, "Simulation service is unavailable")
    return service.results(limit)


@app.get("/api/simulation/transactions")
def simulation_transactions(request: Request, limit: int = Query(100, ge=1, le=1000)):
    service = getattr(request.app.state, "simulation_service", None)
    if service is None:
        raise HTTPException(503, "Simulation service is unavailable")
    return service.transactions(limit)


@app.post("/api/simulation/stop")
def simulation_stop(request: Request):
    service = getattr(request.app.state, "simulation_service", None)
    if service is None:
        raise HTTPException(503, "Simulation service is unavailable")
    try:
        return service.stop()
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/simulation/reset")
def simulation_reset(request: Request):
    service = getattr(request.app.state, "simulation_service", None)
    if service is None:
        raise HTTPException(503, "Simulation service is unavailable")
    try:
        return service.reset()
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc


def _live_readiness(request: Request) -> dict[str, Any]:
    live_provider = getattr(request.app.state, "live_provider", None)
    engine = getattr(request.app.state, "engine", None)
    artifact_status = getattr(request.app.state, "artifact_status", None) or {}
    artifact_ready = bool(artifact_status) and all(item.status != "BLOCKED" for item in artifact_status.values())
    normalization = normalization_readiness(ROOT)
    initialized = bool(live_provider and live_provider.initialized)
    model_inference_ready = bool(engine and engine.models)
    fusion_ready = normalization.status == "READY"
    blockers = []
    if normalization.status != "READY":
        blockers.append("Training-derived normalization artifact unavailable")
    if not initialized:
        blockers.append("LIVE context is not initialized")
    readiness = {
        "artifacts": "READY" if artifact_ready else "BLOCKED",
        "features": "READY" if model_inference_ready else "BLOCKED",
        "normalization": normalization.status,
        "model_inference": "READY" if model_inference_ready else "BLOCKED",
        "fusion": "READY" if fusion_ready else "BLOCKED",
        "guardian": "READY" if fusion_ready else "BLOCKED",
        "trusted_context": "READY" if getattr(request.app.state, "context_registry", None) is not None else "BLOCKED",
        "live_provider": "READY" if live_provider is not None else "BLOCKED",
        "live_context": "READY" if initialized else "BLOCKED",
        "live_inference": "READY" if model_inference_ready and initialized else "BLOCKED",
    }
    return {
        "mode": "LIVE",
        "readiness": readiness,
        "blockers": blockers,
        "context_id": live_provider.context_id if live_provider else None,
        "accounts": live_provider.account_count() if live_provider is not None and hasattr(live_provider, "account_count") else 0,
        "transactions": live_provider.transaction_count() if live_provider is not None and hasattr(live_provider, "transaction_count") else 0,
        "normalization": normalization.as_dict(),
    }


@app.post("/api/live/initialize")
def live_initialize(
    payload: LiveInitializeRequest,
    request: Request,
    _write_guard: None = Depends(_require_demo_write_guard),
):
    live_provider = getattr(request.app.state, "live_provider", None)
    if live_provider is None:
        raise HTTPException(503, "LIVE provider is unavailable")
    try:
        live_provider.initialize(
            payload.context_id,
            [account.model_dump() for account in payload.accounts],
            payload.simulation_seed,
        )
    except ContextError as exc:
        raise HTTPException(409, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, f"LIVE context initialization failed: {type(exc).__name__}") from exc
    return _live_readiness(request)


@app.get("/api/live/status")
def live_status(request: Request):
    return _live_readiness(request)


@app.post("/api/live/submit")
def live_submit(
    payload: PredictionRequest,
    request: Request,
    _write_guard: None = Depends(_require_demo_write_guard),
):
    if payload.mode != ServingMode.LIVE:
        raise HTTPException(409, "LIVE submission requires mode=LIVE")
    return _predict_one(payload, request.app)


@app.post("/api/live/reset")
def live_reset(
    request: Request,
    _write_guard: None = Depends(_require_demo_write_guard),
):
    live_provider = getattr(request.app.state, "live_provider", None)
    if live_provider is None:
        raise HTTPException(503, "LIVE provider is unavailable")
    live_provider.reset()
    return _live_readiness(request)
