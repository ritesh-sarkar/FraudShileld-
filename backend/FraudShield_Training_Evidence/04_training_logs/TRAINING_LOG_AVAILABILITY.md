# Training log availability

This folder contains saved run histories and evaluation outputs actually present in the project workspace.

- **GraphSAGE Edge MLP V5:** `v5_gnn_extratrees/edge_training_history_v5.csv` is the actual per-epoch train-loss and validation-AP history.
- **Extra Trees V5:** tree ensemble has no epoch-based training history; available evidence is the actual 4-fold GroupKFold AP file, model metrics and per-seed test metrics.
- **GraphSAGE Node V5:** five-initialization validation summary, selected seed/best epoch in the manifest, CV records and test metrics are available; a full per-epoch loss log was not saved.
- **XGBoost prototype V6:** per-seed evaluation metrics, feature importance and predictions are available; the original epoch/evaluation history was not saved in this run.
- **Main research XGBoost V7:** actual `xgboost_training_history_v7.json`, test predictions, feature importance, operating points, per-seed metrics and manifest are included.
- **Isolation Forest V1:** unsupervised fit is not epoch-based; artifact metadata exists, but the original 60,000 sampled IDs and original fit stdout/log were not saved.

Missing historical logs/IDs are explicitly identified, not synthetically recreated.
