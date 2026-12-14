# FraudShield complete system architecture

## Status

This phase connects the existing specialist loaders behind explicit contracts. It
**does not retrain models or change any artifact under `artifacts/`**. FraudShield
uses synthetic IBM AMLSim SAR-proxy data and remains a research/demo system; its
policy is `SIMULATION_ONLY` and must not block real transactions.

## Serving boundaries

```mermaid
flowchart LR
  UI[React / Next.js frontend] --> API[FastAPI typed API]
  API --> DEMO[DemoStore: precomputed fixtures]
  API --> ENGINE[FraudShieldInferenceEngine]
  ENGINE --> CTX[Trusted replay context provider]
  CTX --> FE[Causal feature builders]
  FE --> XGB[XGBoost]
  FE --> IF[Isolation Forest]
  FE --> ACC[Account context features]
  ACC --> ET[Extra Trees]
  ACC --> NODE[GraphSAGE Node]
  NODE --> EDGE[GraphSAGE Edge MLP]
  XGB --> FUSE[Explicit four-signal compatibility fusion]
  IF --> FUSE
  ET --> FUSE
  NODE --> FUSE
  EDGE --> FUSE
  FUSE --> POLICY[Simulation-only Guardian]
```

### `PRECOMPUTED_DEMO`

The existing overview, transaction, and account routes read immutable CSV/JSON
fixtures. They do not invoke model artifacts. Responses are labelled
`PRECOMPUTED_DEMO`. Evaluation-only `is_sar_member` is never returned.

### `REPLAY`

Replay requires a registered context containing complete account deposits,
causal historical transactions, trusted split metadata, and a target event
before which all history occurs. Missing state returns `INFERENCE_BLOCKED`; the
service never fills missing deposits/history with fabricated values.

### `LIVE`

The contract includes LIVE for future integration, but it is blocked until an
incremental state provider, fixed time reference, graph state, and score
normalization references are available.

## Model dependency order

1. Transaction features feed XGBoost and Isolation Forest.
2. Historical account features feed Extra Trees and GraphSAGE Node.
3. GraphSAGE Node must produce account embeddings before Edge MLP runs.
4. All five outputs remain independent in the response.
5. The current compatibility fusion accepts four signals. Extra Trees and Node
   are explicitly aggregated as account evidence; this is not a learned
   five-model ensemble and is not calibrated probability.

## Failure semantics

Each model has an independent status (`PASS`, `PARTIAL`, or `BLOCKED`) and error.
A model failure does not disable demo routes. Fusion and Guardian output are
omitted when the required normalized components are unavailable. The API never
returns `ALLOW` as a failure fallback.

## Artifact safety

Artifact filenames are fixed below `artifacts/`; path traversal and uploaded
model files are not accepted. SHA-256 hashes are computed before deserialization
by the validation script. Serialized `joblib` and PyTorch files are trusted local
inputs only and should be run in an isolated environment.

## Readiness

`GET /api/health` reports service status, mode status, artifact hashes, and
per-model runtime status. Static registry `TRAINED_BASELINE` and runtime
readiness are separate facts. A loaded artifact is not evidence of replay parity
or production readiness.
