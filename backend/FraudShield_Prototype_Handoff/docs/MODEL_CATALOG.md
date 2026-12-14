# FraudShield model catalog (prototype baseline)

| Section | Model | What it does | Inputs | Output | Status |
|---|---|---|---|---|---|
| M1 | XGBoost Transaction Fraud | Learns transaction and prior behaviour patterns | amount, time, sender/receiver/pair history | transaction risk score | Trained baseline V6 |
| M2 | Extra Trees Account Risk | Scores account-level suspicious AML typology pattern | historical account context features | account risk score | Trained baseline V5 |
| M3 | GraphSAGE Node | Uses account features + historical graph neighbours | account context features + context adjacency | node risk + 32-d embedding | Trained baseline V5 |
| M4 | GraphSAGE Embedding + Edge MLP | Scores relation between source and destination accounts | src/dst embeddings + edge/time features | graph edge risk | Trained baseline V5 |
| M5 | Isolation Forest | Flags unusual transaction feature patterns without labels | amount, prior counts/averages, time signals | anomaly score | Trained prototype baseline |
| M6 | Risk Fusion | Combines four risk signals | normalized/rank scores | relative fused risk | Fixed weighted rule, not learned |
| M7 | Transaction Guardian | Maps fused score to demo action | fused risk | ALLOW / VERIFY / HOLD | Deterministic demo policy |

## Important distinction
The models are **rough baseline modules** so the frontend developer can design the prototype. They are not final research models. Risk Fusion uses fixed weights and rank-normalized model scores. Guardian bands are only demonstration policy. Neither is a calibrated probability or approved bank decision.

## Current reference test metrics
- XGBoost transaction: AP 47.32%, ROC-AUC 93.67%, test 170,004 transactions / 88 positives.
- Extra Trees account: AP 19.74%, ROC-AUC 62.29%, test 2,892 accounts / 151 positives.
- GraphSAGE node: AP 18.88%, ROC-AUC 63.80%, same 2,892 account test set / 151 positives.
- GraphSAGE embedding + Edge MLP: AP 1.23%, ROC-AUC 78.20%, test 170,004 transactions / 88 positives.
- Isolation Forest: unsupervised anomaly rank; no supervised fraud metric claimed.

All labels are IBM AMLSim synthetic SAR/typology proxies, not verified real-world fraud or money-mule ground truth. Held-out seeds 73 and 97 test stochastic simulation generalization in one AMLSim 1K parameter configuration, not real-bank generalization.
