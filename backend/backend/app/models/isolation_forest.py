"""Isolation Forest anomaly model loader. Higher score means more unusual."""
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from backend.app.inference.artifact_validation import require_allowlisted_artifact

class IsolationForestTransactionModel:
    def __init__(self, artifact_dir: Path):
        bundle_path = require_allowlisted_artifact(artifact_dir, 'isolation_forest_transaction_v1.joblib')
        b = joblib.load(bundle_path)
        self.model = b['model']
        self.feature_columns = list(b['feature_columns'])
        self.reference_sorted = np.asarray(b['reference_scores_sorted'])

    def predict_anomaly(self, features: pd.DataFrame) -> np.ndarray:
        x = features.reindex(columns=self.feature_columns).replace([np.inf, -np.inf], np.nan).fillna(0)
        raw = self.model.score_samples(x)
        return np.clip(1.0 - np.searchsorted(self.reference_sorted, raw, side='right') / len(self.reference_sorted), 0, 1)
