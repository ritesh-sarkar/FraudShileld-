# FraudShield Transaction — Model Provenance

**Package:** `FraudShield_Prototype_Handoff`  
**Package version:** `0.1.0`  
**Mode:** `offline_demo`  
**Package build time:** `2026-11-19 06:49:27 UTC`

## 1. Purpose

This document records where the model artifacts in this frontend handoff came from, which data and splits they were evaluated on, which code loads them, and what their outputs mean. It is intended for frontend developers, reviewers, and project maintainers.

> **Important:** These are prototype baseline artifacts trained/evaluated using IBM AMLSim synthetic SAR/typology proxy labels. They are not verified real-world fraud or money-mule models, and they are not approved to authorize, hold, or block real bank transactions.

## 2. Dataset lineage

| Field | Value |
|---|---|
| Dataset | IBM AMLSim 1K multi-seed synthetic AML simulation |
| Upstream repository | https://github.com/IBM/AMLSim.git |
| Branch / commit | `master` / `7338a4bcb1af9bcfea2201ad7daccfe2a4d569ca` |
| Parameter set | `1K`; 720 simulation steps |
| Historical context cutoff | `2017-06-07T00:00:00Z` |
| Training seeds | `11, 23, 37, 42` |
| Validation seed | `51` |
| Held-out test seeds | `73, 97` |
| Seed separation | Entire simulation seeds are held out by role; account rows are not randomly split across seed roles |
| ID policy | IDs are namespaced as `seed{n}::{original_id}` |

Dataset totals in the multi-seed manifest: **10,122 accounts**, **849,855 transactions/valid edges**, **530 SAR-member proxy accounts**, and **460 SAR transaction proxy labels**.

The held-out seeds test stochastic generalization within the same AMLSim 1K configuration. They do **not** establish generalization to different banks, populations, or real-world fraud. SAR labels represent AMLSim synthetic typology/SAR proxies, not confirmed fraud.

## 3. Model-by-model provenance

### M1 — XGBoost Transaction Fraud

- **Status:** `TRAINED_BASELINE` (V6 artifact in this handoff).
- **Artifact:** `artifacts/xgboost_transaction_v6.json`; feature schema: `artifacts/xgboost_feature_columns_v6.json`.
- **Loader / feature code:** `backend/app/models/xgboost_transaction.py`; `backend/app/feature_engineering/transaction_features.py`.
- **Task:** Rank post-context transactions by AML/SAR-proxy behavioural risk.
- **Feature schema:** 22 inputs covering log amount, time, sender and receiver initial deposits, their earlier activity, pair history, and amount-versus-history ratios. SAR labels are not input features. Historical counts/sums/averages are built from earlier events within each simulation.
- **Artifact inspection:** 450 boosted rounds, 22 input features, max depth 6, learning rate 0.3.
- **Held-out result:** AP **47.32%**, ROC-AUC **93.67%** on 170,004 transactions, including 88 positive proxy-labelled transactions from seeds 73 and 97.
- **Version note:** This handoff includes **XGBoost V6**, not the later Main Research XGBoost V7 artifact.

### M2 — Extra Trees Account Risk

- **Status:** `TRAINED_BASELINE` (V5 artifact).
- **Artifact:** `artifacts/extra_trees_account_v5.joblib`.
- **Loader / feature code:** `backend/app/models/account_extra_trees.py`; `backend/app/feature_engineering/account_features.py`.
- **Task:** Account-level SAR-proxy risk ranking from historical account activity.
- **Feature schema:** 35 account-context features; median imputation is bundled with the estimator. Feature families include incoming/outgoing counts and amounts, partner diversity, active days, counterparty concentration, reciprocal relationships, and flow ratios.
- **Estimator metadata:** 400 trees; `class_weight=balanced`; `max_features=sqrt`; `min_samples_leaf=2`; `random_state=42`.
- **Held-out result:** AP **19.74%**, ROC-AUC **62.29%** on 2,892 accounts, including 151 positive proxy-labelled accounts from seeds 73 and 97.

### M3 — GraphSAGE Node Classifier

- **Status:** `TRAINED_BASELINE` (V5 artifact).
- **Artifacts:** `artifacts/graphsage_node_v5.pt`; preprocessing: `artifacts/graphsage_node_preprocessing_v5.joblib`.
- **Loader / architecture / features:** `backend/app/models/graphsage_node.py`; `backend/app/models/mean_graphsage.py`; `backend/app/feature_engineering/account_features.py`.
- **Task:** Produce account-level graph risk and a 32-dimensional node embedding.
- **Architecture metadata:** Two-layer mean-neighbour GraphSAGE; input 35 features; hidden dimension 64; embedding dimension 32. Preprocessing uses median imputation and standard scaling. The graph uses historical edges at or before the context cutoff.
- **Checkpoint metadata:** selected initialization seed 2025; best epoch 74.
- **Held-out result:** AP **18.88%**, ROC-AUC **63.80%** on the same 2,892-account test population / 151 positives.

### M4 — GraphSAGE Embedding + Edge MLP

- **Status:** `TRAINED_BASELINE` (V5 artifact).
- **Artifacts:** shares the GraphSAGE node checkpoint and preprocessing above; edge head: `artifacts/graphsage_edge_mlp_v5.pt`.
- **Loader / architecture:** `backend/app/models/graphsage_edge.py`; `backend/app/models/edge_mlp.py`; `backend/app/models/mean_graphsage.py`.
- **Task:** Score the relationship between a sender and receiver using their graph embeddings plus transaction/time signals.
- **Input schema:** 134 dimensions: source embedding, destination embedding, absolute embedding difference, elementwise embedding product, log amount, cyclical hour/weekday encodings, and normalized elapsed time. The MLP is `134 → 128 → 64 → 1`, with ReLU and 0.25 dropout.
- **Checkpoint metadata:** embedding dimension 32; selected epoch 12; negative-to-positive training ratio 100:1; context cutoff `2017-06-07T00:00:00Z`.
- **Held-out result:** AP **1.23%**, ROC-AUC **78.20%** on 170,004 transactions / 88 positive proxy-labelled transactions. AP is low under severe class imbalance; treat this as a relative graph signal, not a standalone decision.

### M5 — Isolation Forest Transaction Anomaly

- **Status:** `TRAINED_BASELINE` (unsupervised prototype baseline).
- **Artifact:** `artifacts/isolation_forest_transaction_v1.joblib`.
- **Loader / feature code:** `backend/app/models/isolation_forest.py`; `backend/app/feature_engineering/anomaly_features.py`; transaction history from `transaction_features.py`.
- **Task:** Score unusual transaction behaviour. It does not learn a supervised fraud label.
- **Feature schema:** 13 inputs covering amount, prior sender/receiver/pair counts, amount compared with historical averages, amount relative to initial deposits, and cyclical time signals.
- **Estimator metadata:** 160 trees; contamination 0.01; `random_state=42`. Fit on a random sample of 60,000 post-context transactions from training seeds only. The bundled reference-score distribution converts raw anomaly scores to empirical anomaly percentiles.
- **Evaluation:** No supervised fraud accuracy, precision, recall, or AP claim is made for this unsupervised artifact. Higher score means more unusual, not more certainly fraudulent.

### M6 — Risk Fusion

- **Status:** `PROTOTYPE_RULE_BASED`; not a trained model or learned ensemble meta-classifier.
- **Code:** `backend/app/services/risk_fusion.py`.
- **Rule:** Weighted sum of percentile/rank-normalized component signals: XGBoost 35%, Graph Edge 25%, Account Risk 25%, Anomaly 15%.
- **Meaning:** Relative demo ranking only. It is not a calibrated probability. Percentile normalization is relative to the held-out demo prediction set.

### M7 — Transaction Guardian

- **Status:** `PROTOTYPE_POLICY`; deterministic rules, not an ML model.
- **Code:** `backend/app/services/transaction_guardian.py`.
- **Demo bands:** `<0.65` = ALLOW; `0.65–<0.85` = VERIFY; `>=0.85` = HOLD.
- **Meaning:** UI demonstration policy only. It is not an approved bank rule and must not be used to block real transactions.

## 4. Artifact integrity

The SHA-256 values below identify the exact artifact files shipped in this package. If an artifact is replaced, regenerate this document and `MODEL_PROVENANCE.json`.

| Artifact | Size (bytes) | SHA-256 |
|---|---:|---|
| `xgboost_transaction_v6.json` | 793,145 | `6564ea213815de2dd9572b3681c905491a7c13cadf2b7bc6eb3af589fbd95c59` |
| `xgboost_feature_columns_v6.json` | 566 | `2ac0c17df318e9cd950b8bdeb673a8f276e1b230198c28482c2b4069ce676d10` |
| `extra_trees_account_v5.joblib` | 45,758,491 | `ab5b9d5ae34463e798cb7122005f1c1d350a5ae5fb30f5a2ed44c9e085e08dbc` |
| `graphsage_node_v5.pt` | 39,577 | `025d8cfc529b20b4f2738ba36e4547eef7fed21fcea17ff4d37e1cb329130b0f` |
| `graphsage_node_preprocessing_v5.joblib` | 2,586 | `c7181fc4300ddb5524e46b309151ffd95a6e3268a9c0047fbd309980398f114e` |
| `graphsage_edge_mlp_v5.pt` | 106,101 | `40e69dbee9d8c428a15b94613dd2a582ca29b3cf3b1aa5d04287fbb8b995e14e` |
| `isolation_forest_transaction_v1.joblib` | 733,197 | `b8d7629663fe3d154c09dbf79b7f81477256d61768f97af4c2f435c6024c82b4` |
| `model_registry.json` | 2,497 | `78172ba671756b59dc61954c29348ec7b8a18a29a659cdc123f4fbda5a8dc6b8` |

## 5. Software and reproducibility notes

- Python dependencies and minimum versions are listed in `requirements.txt`; the handoff does not contain a fully pinned environment lockfile.
- The package manifest records that the backend API was tested, model artifacts were load-tested, and Python syntax was checked when the handoff was assembled.
- This handoff remains an **inference/demo bundle**, and now includes a supplemental reproducibility folder at `reproducibility/FraudShield_Training_Evidence/`. That supplement contains the available training notebooks, processed AMLSim source CSVs, seed/sampling ID tables, saved training/evaluation logs, and an inventory of missing historical records. It is not a perfect recovery of every historical run: the original Isolation Forest V1 training notebook and its exact 60,000 sampled IDs were not preserved; GraphSAGE Node V5 full epoch loss logs and XGBoost V6 training-history logs were not preserved. The separate `FraudShield_Transaction` research folder remains the source of truth for further retraining.
- Demo API results are precomputed held-out AMLSim test-seed predictions. The package does not score live bank traffic.
- Do not present synthetic SAR proxy labels as verified real-world fraud, or Risk Fusion scores as calibrated fraud probabilities. Keep a visible simulation/demo-only notice in the frontend.

## 6. Source-of-truth files inside this package

- `PACKAGE_MANIFEST.json` — package build facts and shipped artifact list.
- `artifacts/model_registry.json` — module statuses, headline metrics, fusion weights, and Guardian bands.
- `docs/MODEL_CATALOG.md` — concise model purpose and IO summary.
- `docs/FRONTEND_HANDOFF.md` — frontend pages, labels, API contract, and demo constraints.
- `backend/app/models/` — artifact loaders / model architecture definitions.
- `backend/app/feature_engineering/` — feature construction code.
- `backend/app/services/` — rule-based fusion and demo decision policy.

---
**Provenance scope:** this document describes only the artifacts actually bundled in `FraudShield_Prototype_Handoff` version 0.1.0. It does not silently substitute later research artifacts from the separate main project folder.
