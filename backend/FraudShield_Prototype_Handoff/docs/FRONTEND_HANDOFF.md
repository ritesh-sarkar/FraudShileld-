# Frontend handoff — FraudShield Transaction Prototype

## Product purpose
Design a clickable desktop-first bank transaction monitoring prototype. This is a **presentation/demo interface** backed by precomputed synthetic AMLSim test-seed results. It is not connected to a real bank and must not block real transactions.

## Main navigation / pages
1. **Overview** — KPI cards: transactions monitored, high-risk queue, accounts screened, model status. Risk distribution chart and recent high-risk transactions.
2. **Transaction Monitor** — searchable/filterable table with Transaction ID, time, sender, receiver, amount, fused risk, risk band, decision. Filters: ALLOW / VERIFY / HOLD, seed, date, risk range.
3. **Transaction Detail** — amount and parties; four model signal cards (XGBoost, Graph Edge, Account Risk, Anomaly); fused score; Guardian decision; top reasons; audit timeline placeholder.
4. **Account Intelligence** — account risk, Extra Trees account score, GraphSAGE node score, recent counterparties placeholder, transaction count/volume placeholders only if present in data.
5. **Graph Explorer** — visual network diagram. Use demo nodes/edges; distinguish selected account, counterparties and high-risk relationships. Graph data integration is a design placeholder for this package.
6. **Model Center** — seven module cards listed below, status, purpose and metric/limitation.
7. **Decision & Audit** — simulated ALLOW/VERIFY/HOLD decision records; show that policy is demo-only.

## Model cards (use these exact names)
- XGBoost Transaction Fraud — transaction behavioural score; TRAINED_BASELINE.
- Extra Trees Account Risk — account-level SAR proxy score; TRAINED_BASELINE.
- GraphSAGE Node Classifier — account graph risk and embeddings; TRAINED_BASELINE.
- GraphSAGE Embedding + Edge MLP — relationship/transaction graph score; TRAINED_BASELINE.
- Isolation Forest — unsupervised anomaly score; TRAINED_BASELINE.
- Risk Fusion — weighted score combination; PROTOTYPE_RULE_BASED, not a trained meta-model.
- Transaction Guardian — deterministic policy; PROTOTYPE_POLICY.

## Risk Fusion / Guardian presentation
Current fixture fusion uses **percentile-ranked component scores** so score scales can be shown together. It is an ordinal demo ranking, **not a calibrated fraud probability**. Prototype weights: XGBoost 35%, graph edge 25%, account risk 25%, anomaly 15%. Demo decision bands: below 65% ALLOW, 65–85% VERIFY, 85%+ HOLD. Show a visible `SIMULATION ONLY` tag wherever a decision is displayed.

## API contract
Base URL in local demo: `http://localhost:8000`.
- `GET /api/health` — service status.
- `GET /api/overview` — dashboard summary and module statuses.
- `GET /api/models` — model registry.
- `GET /api/transactions?decision=HOLD&search=seed73&limit=100` — transaction rows.
- `GET /api/transactions/{transaction_id}` — transaction details, signal reasons, Guardian result.
- `GET /api/accounts/{account_id}` — account risk details.
- `POST /api/guardian/evaluate` — pass `{ "xgb_rank_risk":0.8, "edge_rank_risk":0.6, "account_rank_risk":0.7, "anomaly_rank_risk":0.9 }` and get fusion + simulated decision.

## UX requirements
- Use restrained banking/financial visual style; prioritize clarity over decorative effects.
- Risk colors: green = ALLOW/low, amber = VERIFY/medium, red = HOLD/high.
- Show score as `Risk score` or `Relative risk`, never `fraud probability`.
- Display source dataset `IBM AMLSim 1K — synthetic SAR proxy labels`.
- Keep model metrics with their evaluation split and positive sample count; do not display a single accuracy KPI as proof of model quality.
- Mark unsupported/placeholder sections clearly. Do not invent live transaction feed, real bank customers, real SAR filings, or production authorization.

## Demo data fields
`demo_transactions_all_test.csv`: transaction_id, simulation_seed, timestamp, sender_account_id, receiver_account_id, amount, xgboost_risk, graph_edge_risk, sender_account_risk, receiver_account_risk, account_risk, anomaly_score, normalized component ranks, fusion_risk, risk_band, prototype_decision, top_risk_signals.
`demo_account_risks.csv`: account_id, simulation_seed, is_sar_member (evaluation-only; never show as a live UI label), Extra Trees score, GraphSAGE score, account_risk_score.
