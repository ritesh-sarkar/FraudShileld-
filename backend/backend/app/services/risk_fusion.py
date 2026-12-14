"""Prototype weighted risk fusion. Inputs must be percentile-normalized 0..1 ranks.

This is a UX baseline, not a calibrated probability or trained meta-model.
"""
import math

WEIGHTS = {'xgb_rank_risk': 0.35, 'edge_rank_risk': 0.25, 'account_rank_risk': 0.25, 'anomaly_rank_risk': 0.15}


def validate_fusion_components(components: dict[str, float | None]) -> dict[str, float]:
    """Validate and return a complete normalized four-component fusion input."""
    required = ('xgb_rank_risk', 'edge_rank_risk', 'account_rank_risk', 'anomaly_rank_risk')
    missing = [name for name in required if components.get(name) is None]
    if missing:
        raise ValueError(f"missing fusion components: {missing}")
    validated: dict[str, float] = {}
    for name in required:
        try:
            value = float(components[name])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name} must be a finite rank score in the range 0..1") from exc
        if not math.isfinite(value) or not 0.0 <= value <= 1.0:
            raise ValueError(f"{name} must be a finite rank score in the range 0..1")
        validated[name] = value
    return validated


def fuse_validated_risk(components: dict[str, float | None]) -> dict:
    """Validate components, then delegate to the existing fusion implementation."""
    validated = validate_fusion_components(components)
    return fuse_risk(
        xgb_rank_risk=validated['xgb_rank_risk'],
        edge_rank_risk=validated['edge_rank_risk'],
        account_rank_risk=validated['account_rank_risk'],
        anomaly_rank_risk=validated['anomaly_rank_risk'],
    )

def fuse_risk(xgb_rank_risk: float, edge_rank_risk: float, account_rank_risk: float, anomaly_rank_risk: float) -> dict:
    """Fuse four validated rank scores; this is not a five-model stacker.

    Extra Trees and GraphSAGE Node are independently reported by the inference
    engine and explicitly aggregated into ``account_rank_risk`` before this
    legacy four-signal compatibility rule is called.
    """
    import math

    components = {
        'xgb_rank_risk': float(xgb_rank_risk), 'edge_rank_risk': float(edge_rank_risk),
        'account_rank_risk': float(account_rank_risk), 'anomaly_rank_risk': float(anomaly_rank_risk)
    }
    if any(not math.isfinite(value) or not 0.0 <= value <= 1.0 for value in components.values()):
        raise ValueError('fusion inputs must be finite rank scores in the range 0..1')
    score = sum(components[k] * WEIGHTS[k] for k in WEIGHTS)
    return {'fusion_risk': round(float(score), 6), 'component_scores': components,
            'weights': WEIGHTS.copy(), 'is_calibrated_probability': False,
            'normalization': 'explicit percentile reference; not a calibrated probability',
            'ensemble_type': 'four-signal weighted compatibility rule; not a learned five-model ensemble'}
