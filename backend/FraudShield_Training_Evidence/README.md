# FraudShield Training Evidence Pack

This is a reproducibility/evidence supplement for `FraudShield_Prototype_Handoff`. It provides four requested items: **training scripts, processed source data, sampling IDs, and training logs**.

## Folder map

- `01_training_scripts/` — actual notebooks used for AMLSim generation, V5 GraphSAGE/ExtraTrees, V6 XGBoost prototype and V7 main research XGBoost.
- `02_source_data/` — processed multi-seed account, transaction and graph-edge CSVs, plus source manifest/summary.
- `03_sampling_ids/` — account/transaction split IDs, XGBoost prediction IDs, exact reconstructed V5 Edge MLP sample IDs, and sampling manifest.
- `04_training_logs/` — actual persisted training histories, grouped-CV outputs, metrics, per-seed reports and predictions.
- `05_reproducibility_notes/` — lineage, integrity notes and run instructions.

## Included model training scripts

1. `05_amlsim_multi_seed_dataset_builder_FIXED.ipynb` — source data generation.
2. `06_multiseed_gnn_benchmark_v5.ipynb` — Extra Trees account baseline, GraphSAGE Node and GraphSAGE Embedding + Edge MLP.
3. `07_fraudshield_xgboost_baseline_prototype.ipynb` — XGBoost V6 prototype baseline.
4. `08_main_xgboost_transaction_v7.ipynb` — later main-research XGBoost V7 notebook (supplementary; not the V6 model shipped in the original prototype handoff).

The original dedicated Isolation Forest V1 training notebook/script was not preserved in the available package. Its trained artifact and feature/inference implementation are in the handoff. See `01_training_scripts/ISOLATION_FOREST_TRAINING_SOURCE_STATUS.md`.

## Split and sampling policy

- Historical context cutoff: `2017-06-07T00:00:00Z`.
- Train seeds: `11, 23, 37, 42`.
- Validation seed: `51`.
- Held-out test seeds: `73, 97`.
- Entire seeds are held out by role; account/transaction IDs are namespaced as `seed{n}::{original_id}`.
- V5 Edge MLP sample IDs were reconstructed directly from the actual V5 notebook sampling code (`default_rng(2025)`, all train positives + random train negatives capped at 100:1, then shuffle).
- The exact 60,000 Isolation Forest sample IDs were not saved in the original run and are marked unavailable.

## Training log honesty

Only logs that were actually saved are included. Extra Trees is a tree ensemble and does not have epoch logs. GraphSAGE Node's complete epoch loss trace was not preserved. V6 XGBoost's original evaluation history was not preserved. V7 XGBoost training history is included. Missing logs are explicitly listed in `04_training_logs/TRAINING_LOG_AVAILABILITY.md`.

## How to use

Extract this folder inside the existing `FraudShield_Prototype_Handoff` folder, or keep it alongside and share it with the developer/reviewer. Do not replace the existing `artifacts/` directory. The training notebooks are for reproducibility and further research; the frontend should continue to load model artifacts using the inference code already in `backend/app/`.

## Research caveat

AMLSim SAR labels are synthetic AML/typology proxies, not verified real-world fraud or money-mule ground truth. These models are research/prototype baselines and are not authorized to hold or block real bank transactions.
