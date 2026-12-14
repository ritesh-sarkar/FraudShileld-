"""FraudShield prototype demo API. Run: uvicorn backend.app.main:app --reload"""
from pathlib import Path
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from backend.app.services.demo_store import DemoStore
from backend.app.services.risk_fusion import fuse_risk
from backend.app.services.transaction_guardian import decide
from backend.app.services.explainability import build_reasons

ROOT = Path(__file__).resolve().parents[2]
store = DemoStore(ROOT)
app = FastAPI(title='FraudShield Prototype API', version='0.1.0', description='AMLSim demo only; no production banking integration.')
app.add_middleware(CORSMiddleware, allow_origins=['*'], allow_credentials=True, allow_methods=['*'], allow_headers=['*'])

@app.get('/api/health')
def health():
    return {'status':'ok','environment':'prototype','data_source':'precomputed AMLSim held-out test predictions'}

@app.get('/api/overview')
def overview():
    return store.overview

@app.get('/api/models')
def models():
    return {'models': store.overview['model_status']}

@app.get('/api/transactions')
def transactions(decision: str|None=None, search: str|None=None, limit: int=Query(100,ge=1,le=500)):
    return {'count':len(store.get_transactions(decision,search,limit)), 'items':store.get_transactions(decision,search,limit)}

@app.get('/api/transactions/{transaction_id}')
def transaction_detail(transaction_id: str):
    row=store.get_transaction(transaction_id)
    if row is None: raise HTTPException(404,'Transaction not found in demo set')
    parts={'xgb_rank_risk':row['xgb_rank_risk'],'edge_rank_risk':row['edge_rank_risk'],'account_rank_risk':row['account_rank_risk'],'anomaly_rank_risk':row['anomaly_rank_risk']}
    return {'transaction':row,'reasons':build_reasons(parts), 'decision':decide(row['fusion_risk'])}

@app.get('/api/accounts/{account_id}')
def account_detail(account_id: str):
    row=store.get_account(account_id)
    if row is None: raise HTTPException(404,'Account not found in demo set')
    # The synthetic SAR label is kept for offline evaluation only; do not expose it to the UI.
    row.pop('is_sar_member', None)
    return row

@app.post('/api/guardian/evaluate')
def evaluate(payload: dict):
    required=['xgb_rank_risk','edge_rank_risk','account_rank_risk','anomaly_rank_risk']
    missing=[k for k in required if k not in payload]
    if missing: raise HTTPException(400, f'Missing inputs: {missing}')
    fused=fuse_risk(**{k:float(payload[k]) for k in required})
    action=decide(fused['fusion_risk'])
    return {'fusion':fused,'guardian':action,'reasons':build_reasons(fused['component_scores'])}
