from backend.app.services.risk_fusion import fuse_risk
from backend.app.services.transaction_guardian import decide

def test_decision_bands():
    assert decide(0.20)['decision']=='ALLOW'
    assert decide(0.70)['decision']=='VERIFY'
    assert decide(0.90)['decision']=='HOLD'

def test_fusion_weights_sum_to_one():
    from backend.app.services.risk_fusion import WEIGHTS
    assert abs(sum(WEIGHTS.values())-1.0)<1e-9
