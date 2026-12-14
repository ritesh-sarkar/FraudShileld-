"""Simple human-readable reason builder for the frontend prototype."""
def build_reasons(component_scores: dict, top_n: int = 3):
    labels = {
        'xgb_rank_risk': 'Transaction behavior is unusual',
        'edge_rank_risk': 'Sender-receiver graph relationship is unusual',
        'account_rank_risk': 'Sender or receiver account has elevated risk',
        'anomaly_rank_risk': 'Transaction pattern deviates from learned normal behavior'
    }
    ranked = sorted(component_scores.items(), key=lambda item: item[1], reverse=True)[:top_n]
    return [{'code': k.upper(), 'label': labels.get(k, k), 'score': round(float(v), 4)} for k, v in ranked]
