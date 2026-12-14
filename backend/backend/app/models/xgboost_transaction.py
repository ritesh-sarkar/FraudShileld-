"""XGBoost transaction-level behavior classifier loader."""
from pathlib import Path
import json
import numpy as np
import pandas as pd
from xgboost import XGBClassifier
from backend.app.inference.artifact_validation import require_allowlisted_artifact

class XGBoostTransactionModel:
    """Loads the V6 baseline and scores an already engineered transaction feature frame."""
    def __init__(self, artifact_dir: Path):
        model_path = require_allowlisted_artifact(artifact_dir, 'xgboost_transaction_v6.json')
        manifest_path = require_allowlisted_artifact(artifact_dir, 'xgboost_feature_columns_v6.json')
        self.model = XGBClassifier()
        self.model.load_model(str(model_path))
        self.feature_columns = json.loads(manifest_path.read_text())

    def predict_risk(self, feature_frame: pd.DataFrame) -> np.ndarray:
        missing = [c for c in self.feature_columns if c not in feature_frame.columns]
        if missing:
            raise ValueError(f'Missing XGBoost transaction features: {missing}')
        x = feature_frame[self.feature_columns].replace([np.inf, -np.inf], np.nan).fillna(0)
        return self.model.predict_proba(x)[:, 1]
