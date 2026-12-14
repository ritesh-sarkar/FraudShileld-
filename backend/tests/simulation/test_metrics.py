import math

from backend.app.services.risk_fusion import fuse_risk
from backend.app.services.transaction_guardian import decide
from backend.simulation.metrics import summarize_results


def test_fusion_and_guardian_boundaries_are_preserved():
    below = fuse_risk(0.649999, 0.649999, 0.649999, 0.649999)
    assert decide(below["fusion_risk"])["decision"] == "ALLOW"
    assert decide(0.65)["decision"] == "VERIFY"
    assert decide(0.849999)["decision"] == "VERIFY"
    assert decide(0.85)["decision"] == "HOLD"
    assert decide(0)["decision"] == "ALLOW"


def test_metrics_are_descriptive_and_no_fake_detection_rate():
    records = [
        {
            "latency_ms": 10,
            "guardian_decision": "ALLOW",
            "scenario_annotation": "normal",
            "processing_error": None,
            "prediction_succeeded": True,
            "model_results": {
                "xgboost_transaction": {"executed": True, "latency_ms": 2, "raw_model_score": 0.2}
            },
        }
    ]
    summary = summarize_results(records)
    assert summary["events_recorded"] == 1
    assert summary["successful_predictions"] == 1
    assert summary["latency_ms"]["mean"] == 10
    assert summary["synthetic_scenario_detection_rate"] is None
