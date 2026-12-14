# FraudShield ensemble architecture

## Five independent specialist outputs

| Model | Output | Dependency | Interpretation |
|---|---|---|---|
| XGBoost Transaction | raw transaction score | causal transaction features | supervised behavioral baseline |
| Extra Trees Account | account score | account context features | account SAR-proxy baseline |
| GraphSAGE Node | account score + embedding | account context + historical graph | graph account baseline |
| GraphSAGE Edge MLP | transaction relationship score | Node embeddings + event fields | graph relationship baseline |
| Isolation Forest | empirical anomaly rank | causal transaction features | unusualness, not fraud probability |

GraphSAGE Node is a feature dependency for GraphSAGE Edge. It is not the
fusion layer and is not a sixth model combining the other outputs.

## Current fusion boundary

`risk_fusion.py` retains the documented four-input rule:

- XGBoost rank: 35%
- Graph edge rank: 25%
- Explicit account aggregate: 25%
- Anomaly rank: 15%

Extra Trees and GraphSAGE Node remain separate in API model results. The engine
uses the maximum valid sender/receiver account evidence for the explicit account
aggregate. This preserves the existing policy contract without falsely claiming
a trained five-model meta-learner.

The result is an ordinal relative-risk score, not a calibrated fraud
probability. Normalization requires a trusted reference distribution; per-request
ranking is not used.

## Degraded operation

- Missing specialist output is visible in `models[].status`.
- No silent substitution from demo CSVs is allowed.
- Fusion is omitted if any required signal is unavailable.
- Guardian decisions are returned only when fusion is complete and are always
  marked `SIMULATION_ONLY`.

## Future replacement

A trained stacker may implement the same internal interface later, but it must
be validated on a separate calibration/validation split and must not tune
thresholds against the final test set. Existing artifacts remain immutable.
