import math

import pytest

from backend.app.services.risk_fusion import fuse_risk
from backend.app.services.transaction_guardian import decide


def test_decision_bands():
    assert decide(0.20)['decision']=='ALLOW'
    assert decide(0.70)['decision']=='VERIFY'
    assert decide(0.90)['decision']=='HOLD'


def test_decision_boundaries_are_stable():
    assert decide(0.65)['decision'] == 'VERIFY'
    assert decide(0.85)['decision'] == 'HOLD'


@pytest.mark.parametrize('score', [math.nan, math.inf, -math.inf, -0.01, 1.01])
def test_guardian_rejects_invalid_scores(score):
    with pytest.raises(ValueError, match='finite numeric score'):
        decide(score)

def test_fusion_weights_sum_to_one():
    from backend.app.services.risk_fusion import WEIGHTS
    assert abs(sum(WEIGHTS.values())-1.0)<1e-9
