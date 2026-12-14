import math

import pytest

from backend.app.services.risk_fusion import fuse_validated_risk, validate_fusion_components
from backend.app.services.transaction_guardian import decide


def test_fusion_exact_formula_and_weights():
    result = fuse_validated_risk({
        "xgb_rank_risk": 0.2,
        "edge_rank_risk": 0.4,
        "account_rank_risk": 0.6,
        "anomaly_rank_risk": 0.8,
    })
    assert result["fusion_risk"] == 0.44
    assert result["weights"] == {
        "xgb_rank_risk": 0.35,
        "edge_rank_risk": 0.25,
        "account_rank_risk": 0.25,
        "anomaly_rank_risk": 0.15,
    }
    assert result["is_calibrated_probability"] is False


@pytest.mark.parametrize("components", [
    {},
    {"xgb_rank_risk": 0.2},
    {
        "xgb_rank_risk": 0.2,
        "edge_rank_risk": 0.2,
        "account_rank_risk": None,
        "anomaly_rank_risk": 0.2,
    },
])
def test_fusion_missing_components_are_rejected(components):
    with pytest.raises(ValueError, match="missing fusion components"):
        validate_fusion_components(components)


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf, -0.01, 1.01])
def test_fusion_invalid_component_is_rejected(value):
    with pytest.raises(ValueError, match="finite rank score"):
        validate_fusion_components({
            "xgb_rank_risk": value,
            "edge_rank_risk": 0.2,
            "account_rank_risk": 0.3,
            "anomaly_rank_risk": 0.4,
        })


@pytest.mark.parametrize(
    ("risk", "decision"),
    [
        (0.649999, "ALLOW"),
        (0.65, "VERIFY"),
        (0.849999, "VERIFY"),
        (0.85, "HOLD"),
    ],
)
def test_guardian_boundaries(risk, decision):
    assert decide(risk)["decision"] == decision


@pytest.mark.parametrize("risk", [math.nan, math.inf, -math.inf, -0.01, 1.01])
def test_guardian_invalid_input_never_returns_allow(risk):
    with pytest.raises(ValueError):
        decide(risk)
