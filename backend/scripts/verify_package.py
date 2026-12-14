from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]

REQUIRED_FILES = [
    'artifacts/xgboost_transaction_v6.json',
    'artifacts/xgboost_feature_columns_v6.json',
    'artifacts/extra_trees_account_v5.joblib',
    'artifacts/graphsage_node_v5.pt',
    'artifacts/graphsage_node_preprocessing_v5.joblib',
    'artifacts/graphsage_edge_mlp_v5.pt',
    'artifacts/isolation_forest_transaction_v1.joblib',
    'artifacts/model_registry.json',
    'demo_data/demo_transactions_all_test.csv',
    'demo_data/demo_account_risks.csv',
    'demo_data/dashboard_overview.json',
]


def verify_package(root: Path = ROOT) -> tuple[list[str], pd.DataFrame]:
    missing = [p for p in REQUIRED_FILES if not (root / p).is_file()]
    if missing:
        raise RuntimeError(f"Missing package files: {missing}")
    tx = pd.read_csv(root / "demo_data/demo_transactions_all_test.csv")
    if not tx.transaction_id.is_unique:
        raise RuntimeError("Duplicate transaction IDs")
    required_columns = {
        "fusion_risk", "prototype_decision", "xgboost_risk",
        "graph_edge_risk", "account_risk", "anomaly_score",
    }
    if not required_columns.issubset(tx.columns):
        raise RuntimeError("Missing required transaction fixture columns")
    if not tx.prototype_decision.isin(["ALLOW", "VERIFY", "HOLD"]).all():
        raise RuntimeError("Invalid prototype decision")
    return missing, tx


if __name__ == "__main__":
    try:
        _, tx = verify_package()
        print("Package check passed. Demo transactions:", len(tx))
    except Exception as exc:
        raise SystemExit(str(exc))
