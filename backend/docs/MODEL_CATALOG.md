# FraudShield model catalog

Runtime integration status is distinct from static training status. No model was
retrained and no artifact was modified during the engineering phase.

| Model | Purpose | Input/output | Training status | Runtime integration |
|---|---|---|---|---|
| XGBoost Transaction Fraud | Causal transaction behavior | 22 V6 features → raw score | TRAINED_BASELINE | PARTIAL: loader/manual schema score proven; full replay parity blocked |
| Extra Trees Account Risk | Account-level SAR-proxy behavior | 35 V5 context features → raw score | TRAINED_BASELINE | PARTIAL/BLOCKED until trusted runtime context/load validation |
| GraphSAGE Node Classifier | Account graph risk and embeddings | account features + adjacency → score + embedding | TRAINED_BASELINE | PARTIAL/BLOCKED until graph context/load validation |
| GraphSAGE + Edge MLP | Sender/receiver relationship | node embeddings + temporal/amount → raw score | TRAINED_BASELINE | PARTIAL/BLOCKED until Node dependency and fixed time reference validate |
| Isolation Forest | Unsupervised unusualness | 13 causal features → anomaly rank | TRAINED_BASELINE | PARTIAL/BLOCKED until bundle/context validation |
| Risk Fusion | Four-signal compatibility rule | normalized ranks → relative risk | PROTOTYPE_RULE_BASED | Not a learned five-model ensemble |
| Transaction Guardian | Deterministic demo bands | fused relative risk → ALLOW/VERIFY/HOLD | PROTOTYPE_POLICY | SIMULATION_ONLY |

## Fusion distinction

Extra Trees and GraphSAGE Node are kept as independent specialist outputs. The
legacy fusion accepts four inputs and receives an explicit account aggregate;
it is not a trained meta-model and is not calibrated probability.

## Reference metrics

- XGBoost: AP 47.32%, ROC-AUC 93.67%.
- Extra Trees: AP 19.74%, ROC-AUC 62.29%.
- GraphSAGE Node: AP 18.88%, ROC-AUC 63.80%.
- GraphSAGE Edge: AP 1.23%, ROC-AUC 78.20%.
- Isolation Forest: no supervised fraud metric claimed.

All labels are IBM AMLSim synthetic SAR/typology proxies. Held-out test seeds
73 and 97 do not establish real-bank generalization or production readiness.

## Reconstructed XGBoost V7 runtime note

Normal replay/LIVE/RTFDS startup prefers `artifacts/rebuilt_v2/xgboost_transaction_v7.json`
as a separately reconstructed model. Existing `rebuilt_v1` XGBoost remains the explicit
fallback. The original V6 artifact remains unchanged and is not used as an automatic fallback.
