# Isolation Forest V1 — training source status

The handoff package includes the trained artifact `artifacts/isolation_forest_transaction_v1.joblib`, feature code and inference loader. Its recorded metadata states: 160 trees, contamination 0.01, random_state 42, fitted on a random sample of 60,000 post-context transactions from training seeds only.

The original dedicated training script/notebook and the exact 60,000 sampled transaction IDs were not present in the saved handoff or available experiment outputs when this evidence pack was assembled. Therefore they are not represented here as original source. Do not treat a newly written reconstruction as the exact historical training run. A fully reproducible rerun should save the sample IDs and fit log explicitly.
