# Data and feature contract

## Prediction event

A model-backed request requires a non-empty transaction ID, timezone-aware UTC
timestamp, non-empty sender and receiver IDs, finite non-negative amount, mode,
and trusted `context_id`. Clients cannot authoritatively provide split metadata
or evaluation labels.

## Replay context

The context provider must supply:

- `accounts`: unique `account_id`, finite non-negative `initial_deposit`;
- `transactions`: unique IDs, sender/receiver IDs, amount, UTC timestamp,
  `simulation_seed`, and `split_role`;
- a simulation seed and optional stable reference timestamp.

Every historical row must be strictly earlier than the target event. Same-time
and future rows are rejected. Account IDs used by transaction endpoints must be
covered by the account table. Missing state is an incomplete context, not zero.

## Feature schemas

### XGBoost V6 (22 ordered columns)

`log_amount`, `hour`, `day_of_week`, `days_from_start`,
`sender_initial_deposit`, `receiver_initial_deposit`,
`sender_prior_count_log`, `sender_prior_sum_log`, `sender_prior_avg_log`,
`sender_prior_active_days`, `receiver_prior_count_log`,
`receiver_prior_sum_log`, `receiver_prior_avg_log`,
`receiver_prior_active_days`, `pair_prior_count_log`, `pair_prior_sum_log`,
`pair_prior_avg_log`, `amount_vs_sender_avg`, `amount_vs_receiver_avg`,
`amount_vs_pair_avg`, `amount_to_sender_deposit`,
`amount_to_receiver_deposit`.

### Isolation Forest (13 ordered columns)

The anomaly builder maps the causal transaction frame to its manifest and adds
cyclic hour/day features. Anomaly is an unusualness rank, not a supervised fraud
probability.

### Account and graph features

The account builder computes historical in/out behavior, partners,
concentration, activity, gaps, reciprocity, and deposit features. GraphSAGE Node
uses these features plus a graph adjacency from context; Edge uses source and
destination embeddings with amount and cyclic temporal features.

## Leakage controls

- SAR labels are not required by any feature builder.
- Labels must never be copied into context or request inputs.
- Causal history excludes same-time and future events.
- History is processed by simulation seed to prevent cross-seed contamination.
- Batch-relative time references must not be treated as stable live semantics.

Full stored-score parity remains blocked until the original raw deposits and
complete historical context are supplied.
