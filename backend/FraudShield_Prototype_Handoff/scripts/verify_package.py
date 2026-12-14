from pathlib import Path
import json, pandas as pd
ROOT=Path(__file__).resolve().parents[1]
required=['artifacts/xgboost_transaction_v6.json','artifacts/extra_trees_account_v5.joblib','artifacts/graphsage_node_v5.pt','artifacts/graphsage_edge_mlp_v5.pt','artifacts/isolation_forest_transaction_v1.joblib','demo_data/demo_transactions_all_test.csv','demo_data/demo_account_risks.csv','demo_data/dashboard_overview.json']
missing=[p for p in required if not (ROOT/p).exists()]
if missing: raise SystemExit(f'Missing package files: {missing}')
tx=pd.read_csv(ROOT/'demo_data/demo_transactions_all_test.csv')
assert tx.transaction_id.is_unique
assert {'fusion_risk','prototype_decision','xgboost_risk','graph_edge_risk','account_risk','anomaly_score'}.issubset(tx.columns)
assert tx.prototype_decision.isin(['ALLOW','VERIFY','HOLD']).all()
print('Package check passed. Demo transactions:',len(tx))
