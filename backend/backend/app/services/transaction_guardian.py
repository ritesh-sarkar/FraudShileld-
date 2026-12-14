"""Deterministic prototype policy engine. Never treat these bands as bank policy."""

from __future__ import annotations

import math


def decide(fusion_risk: float) -> dict:
    """Map one validated relative-risk score to the demo policy bands.

    Validation lives here as well as at the API/fusion boundaries so callers
    cannot turn an invalid value such as ``NaN`` into an apparent ``ALLOW``.
    Valid thresholds and response fields are intentionally unchanged.
    """
    try:
        score = float(fusion_risk)
    except (TypeError, ValueError) as exc:
        raise ValueError("fusion_risk must be a finite numeric score in the range 0..1") from exc
    if not math.isfinite(score) or not 0.0 <= score <= 1.0:
        raise ValueError("fusion_risk must be a finite numeric score in the range 0..1")
    if score >= 0.85:
        action, band, review = 'HOLD', 'HIGH', 'Manual review required (demo)'
    elif score >= 0.65:
        action, band, review = 'VERIFY', 'MEDIUM', 'Step-up verification required (demo)'
    else:
        action, band, review = 'ALLOW', 'LOW', 'No additional step in demo policy'
    return {'decision': action, 'risk_band': band, 'review_message': review,
            'policy_mode': 'SIMULATION_ONLY', 'thresholds': {'allow_max': 0.65, 'verify_min': 0.65, 'hold_min': 0.85}}
