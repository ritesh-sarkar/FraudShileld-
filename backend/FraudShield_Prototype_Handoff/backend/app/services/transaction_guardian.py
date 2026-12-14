"""Deterministic prototype policy engine. Never treat these bands as bank policy."""
def decide(fusion_risk: float) -> dict:
    score = float(fusion_risk)
    if score >= 0.85:
        action, band, review = 'HOLD', 'HIGH', 'Manual review required (demo)'
    elif score >= 0.65:
        action, band, review = 'VERIFY', 'MEDIUM', 'Step-up verification required (demo)'
    else:
        action, band, review = 'ALLOW', 'LOW', 'No additional step in demo policy'
    return {'decision': action, 'risk_band': band, 'review_message': review,
            'policy_mode': 'SIMULATION_ONLY', 'thresholds': {'allow_max': 0.65, 'verify_min': 0.65, 'hold_min': 0.85}}
