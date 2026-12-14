# Frontend–FastAPI integration

## Product warning

FraudShield is a synthetic IBM AMLSim prototype. All Guardian decisions are
`SIMULATION_ONLY`; scores are relative risk, not fraud probability. The UI must
never authorize, block, or hold a real transaction.

## Mode matrix

| Mode | UI use | Data source | Availability |
|---|---|---|---|
| `PRECOMPUTED_DEMO` | dashboard and fixture browsing | CSV/JSON fixtures | ready |
| `REPLAY` | model-backed inspection | registered causal context | blocked until context provider is registered |
| `LIVE` | future production-like flow | state/event provider | blocked |

## Endpoints

- `GET /api/health`: readiness and model statuses.
- `GET /api/models`: registry plus runtime validation.
- `GET /api/overview`: precomputed dashboard.
- `GET /api/transactions`: precomputed transaction list.
- `GET /api/transactions/{id}`: precomputed detail.
- `GET /api/accounts/{id}`: account scores without evaluation labels.
- `POST /api/predict`: typed replay/live model request.
- `POST /api/predict/batch`: ordered bounded batch.
- `POST /api/guardian/evaluate`: pure four-score compatibility calculator.

## JavaScript example

```js
const response = await fetch(`${API_BASE}/api/predict`, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({
    transaction_id: "seed73::new-event",
    timestamp: "2017-08-24T00:00:00Z",
    sender_account_id: "seed73::34",
    receiver_account_id: "seed73::1260",
    amount: 617.83,
    mode: "REPLAY",
    context_id: "trusted-context-73"
  })
});
const body = await response.json();
if (!response.ok) {
  // Render body.detail.code/message; never invent a decision.
  throw new Error(body.detail?.message || "Inference unavailable");
}
```

## UI states

- `ready`: show model cards and relative risk.
- `degraded`: show each unavailable model and suppress fused decision when it is
  absent.
- `blocked`: show context/mode remediation, not ALLOW.
- `PRECOMPUTED_DEMO`: show a persistent Demo/Synthetic banner.

Render all five model cards independently. GraphSAGE Node is account evidence
and supplies embeddings to Edge MLP; it is not a fusion model. The existing
weighted compatibility fusion has four inputs and is not a learned five-model
ensemble.

## Security and data handling

Configure `FRAUDSHIELD_CORS_ORIGINS` to the frontend origin. Do not use wildcard
credentials. Do not log full transaction payloads. Do not send `is_sar_member`
to the browser.

## Unsupported claims

Do not claim live transaction feed, real SAR filings, calibrated probability,
production authorization, graph explorer completeness, or exact replay parity
until the documented context and validation evidence exists.
