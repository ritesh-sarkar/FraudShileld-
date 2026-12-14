"""Extra Trees account baseline loader. Input must use V5 account context features."""
from pathlib import Path
import joblib
import pandas as pd
from backend.app.inference.artifact_validation import require_allowlisted_artifact

class ExtraTreesAccountModel:
    def __init__(self, artifact_dir: Path):
        bundle_path = require_allowlisted_artifact(artifact_dir, 'extra_trees_account_v5.joblib')
        bundle = joblib.load(bundle_path)
        self.imputer = bundle['imputer']
        self.model = bundle['model']
        self.feature_columns = list(bundle['feature_columns'])
        self.threshold = float(bundle['threshold'])

    def predict_risk(self, features: pd.DataFrame):
        x = features.reindex(columns=self.feature_columns)
        return self.model.predict_proba(self.imputer.transform(x))[:, 1]
