# FraudShield manual review checklist

## Runtime and artifacts

- [ ] Run `python -m scripts.validate_models` in an isolated environment.
- [ ] Confirm every model has an explicit PASS, PARTIAL, or BLOCKED status.
- [ ] Compare reported hashes with the reviewed artifact inventory.
- [ ] Confirm no artifact under `artifacts/` changed.
- [ ] Confirm no uploaded or user-supplied model path is accepted.

## Data and leakage

- [ ] Confirm every replay context includes account deposits and complete causal
      history.
- [ ] Confirm future and same-time history is rejected.
- [ ] Confirm `is_sar_member` never appears in request, feature, or public
      account response.
- [ ] Confirm simulation seeds are isolated.
- [ ] Confirm no score is labelled fraud probability.

## API behavior

- [ ] `GET /api/health` reports actual degraded/blocked readiness.
- [ ] `GET /api/models` separates training status from runtime status.
- [ ] Demo routes are visibly `PRECOMPUTED_DEMO`.
- [ ] `POST /api/predict` rejects missing context and does not fall back to demo
      rows.
- [ ] `LIVE` returns `INFERENCE_BLOCKED` until state provider integration exists.
- [ ] Invalid IDs, timestamps, amounts, fields, and scores receive typed errors.
- [ ] No complete financial payloads are logged.

## Model orchestration

- [ ] All five specialist outputs are returned independently.
- [ ] GraphSAGE Node runs before Edge MLP.
- [ ] A failed model is visible and does not crash unrelated demo routes.
- [ ] Fusion is omitted when required components are missing.
- [ ] Guardian decisions include `SIMULATION_ONLY`.
- [ ] Account aggregation is documented as a compatibility rule, not a trained
      five-model ensemble.

## Frontend acceptance

- [ ] Render loading, degraded, blocked, and model-error states.
- [ ] Display relative risk and source/reference metadata.
- [ ] Display synthetic AMLSim disclaimer.
- [ ] Never hardcode ALLOW/VERIFY/HOLD after a failed request.
- [ ] Do not expose evaluation labels or claim graph/live support when blocked.

## Training gate

- [ ] Do not start training until raw context, feature parity, leakage review,
      calibration data, threshold policy, and human-review controls are approved.
