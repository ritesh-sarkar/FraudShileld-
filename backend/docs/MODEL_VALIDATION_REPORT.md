# Model validation report

Date: 2026-12-03  
Scope: runtime loading and contract integration only; no retraining and no
artifact modification.

## Classification semantics

- **PASS**: integrity, load, contract smoke, deterministic output, and required
  serving context are proven.
- **PARTIAL**: trusted artifact and some runtime checks work, but parity,
  normalization, or serving context is incomplete.
- **BLOCKED**: artifact, dependency, loader, contract, or required context
  prevents safe scoring.

## Current evidence

| Model | Artifact | Expected initial runtime state | Limitation |
|---|---|---|---|
| XGBoost Transaction | `xgboost_transaction_v6.json` | PARTIAL | Existing isolated test loaded it and produced finite `0.03196099400520325` from a schema-valid manual row; original fixture parity is blocked by missing deposits/history. |
| Extra Trees Account | `extra_trees_account_v5.joblib` | PARTIAL/BLOCKED pending environment | Requires trusted joblib load and 35 account-context columns; demo account CSV contains scores, not source features. |
| GraphSAGE Node | `graphsage_node_v5.pt` + preprocessing | PARTIAL/BLOCKED pending environment | Requires Torch, account feature context, graph adjacency, and account deposits. |
| GraphSAGE Edge | `graphsage_edge_mlp_v5.pt` | PARTIAL/BLOCKED pending Node | Requires Node embeddings and stable temporal reference; current loader uses batch-relative time. |
| Isolation Forest | `isolation_forest_transaction_v1.joblib` | PARTIAL/BLOCKED pending environment | Requires causal transaction features and a valid reference-score array. |

Run the read-only validator from the project root:

```text
python -m scripts.validate_models
```

The command prints per-model artifact SHA-256, file checks, loader result, and
error category. It exits nonzero if any model is blocked. It does not rewrite
artifacts.

## Artifact hashes observed on 2026-12-03

These hashes are evidence for the inspected files, not a permission to replace
or download them:

- `extra_trees_account_v5.joblib`: `ab5b9d5ae34463e798cb7122005f1c1d350a5ae5fb30f5a2ed44c9e085e08dbc`
- `graphsage_edge_mlp_v5.pt`: `40e69dbee9d8c428a15b94613dd2a582ca29b3cf3b1aa5d04287fbb8b995e14e`
- `graphsage_node_preprocessing_v5.joblib`: `c7181fc4300ddb5524e46b309151ffd95a6e3268a9c0047fbd309980398f114e`
- `graphsage_node_v5.pt`: `025d8cfc529b20b4f2738ba36e4547eef7fed21fcea17ff4d37e1cb329130b0f`
- `isolation_forest_transaction_v1.joblib`: `b8d7629663fe3d154c09dbf79b7f81477256d61768f97af4c2f435c6024c82b4`
- `xgboost_transaction_v6.json`: `6564ea213815de2dd9572b3681c905491a7c13cadf2b7bc6eb3af589fbd95c59`

## Not proven

- Exact parity against stored transaction rows, because the package does not
  include original `initial_deposit` data and complete pre-event transaction
  context.
- Production fraud performance: labels are synthetic SAR proxies.
- Calibrated probability or safe operational thresholds.
- Live state updates, persistence, authorization, or bank connectivity.

A successful import or artifact load is not a production-readiness result.
