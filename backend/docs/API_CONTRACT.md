# FraudShield API contract

Base URL: `http://localhost:8000`.

## Modes

- `PRECOMPUTED_DEMO`: read-only fixture routes; not a new prediction.
- `REPLAY`: model-backed inference with a complete registered causal context.
- `LIVE`: reserved contract; currently returns `INFERENCE_BLOCKED`.

All decisions are `SIMULATION_ONLY`. Scores are relative/rank risk, never
calibrated fraud probability.

## `POST /api/predict`

Request:

```json
{
  "transaction_id": "seed73::new-event",
  "timestamp": "2017-08-24T00:00:00Z",
  "sender_account_id": "seed73::34",
  "receiver_account_id": "seed73::1260",
  "amount": 617.83,
  "mode": "REPLAY",
  "context_id": "trusted-context-73"
}
```

The service rejects naive timestamps, negative/non-finite amounts, blank IDs,
unknown fields, missing context, future history, and unavailable model paths.
A valid response contains `models` with all five model IDs, independent statuses,
raw scores, normalized scores where available, errors, `fusion`, `guardian`,
reasons, mode, versions, feature schema version, and disclaimer.

- `200`: inference result (possibly `PARTIAL`, with fusion omitted).
- `409`: context or serving mode is blocked.
- `422`: request validation failed.
- `503`: engine/model failure.

## `POST /api/predict/batch`

Accepts 1–100 `items`, preserves order, and returns per-row blocked/error
objects. It never falls back to a demo fixture.

## Readiness

`GET /api/health` returns `ready`, `degraded`, or `blocked`, per-model artifact
hash and runtime state, mode readiness, and feature-schema version.

`GET /api/models` returns static registry training status separately from runtime
validation. `TRAINED_BASELINE` means an artifact was trained; it does not mean
that live inference is ready.

## Demo routes

- `GET /api/overview`
- `GET /api/transactions?decision=HOLD&search=seed73&limit=100`
- `GET /api/transactions/{transaction_id}`
- `GET /api/accounts/{account_id}`

These are `PRECOMPUTED_DEMO` responses. Account evaluation labels are excluded.

## Compatibility policy endpoint

`POST /api/guardian/evaluate` accepts four finite rank scores and computes the
legacy weighted compatibility fusion. It does **not** invoke model artifacts.
Its response is labelled `PURE_POLICY_CALCULATOR`.

## Frontend error handling

Show degraded model cards and context errors directly; do not hardcode a HOLD or
ALLOW fallback. Display `SIMULATION ONLY`, `relative risk`, synthetic AMLSim
source, and unavailable model reasons on every model-backed decision view.
