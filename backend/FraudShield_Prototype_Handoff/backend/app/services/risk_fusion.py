"""Prototype weighted risk fusion. Inputs must be percentile-normalized 0..1 ranks.

This is a UX baseline, not a calibrated probability or trained meta-model.
"""
WEIGHTS = {'xgb_rank_risk': 0.35, 'edge_rank_risk': 0.25, 'account_rank_risk': 0.25, 'anomaly_rank_risk': 0.15}

def fuse_risk(xgb_rank_risk: float, edge_rank_risk: float, account_rank_risk: float, anomaly_rank_risk: float) -> dict:
    components = {
        'xgb_rank_risk': float(xgb_rank_risk), 'edge_rank_risk': float(edge_rank_risk),
        'account_rank_risk': float(account_rank_risk), 'anomaly_rank_risk': float(anomaly_rank_risk)
    }
    score = sum(components[k] * WEIGHTS[k] for k in WEIGHTS)
    return {'fusion_risk': round(float(score), 6), 'component_scores': components,
            'weights': WEIGHTS.copy(), 'is_calibrated_probability': False,
            'normalization': 'percentile rank within held-out demo prediction set'}
