from __future__ import annotations

from collections import Counter, defaultdict
from statistics import median
from typing import Any


def percentile(values: list[float], percentile_value: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round((percentile_value / 100.0) * (len(ordered) - 1)))))
    return float(ordered[index])


def summarize_results(records: list[dict[str, Any]]) -> dict[str, Any]:
    latencies = [float(record["latency_ms"]) for record in records if record.get("latency_ms") is not None]
    guardian_counts = Counter(record.get("guardian_decision") for record in records if record.get("guardian_decision"))
    scenario_counts = Counter(record.get("scenario_annotation") for record in records)
    model_executions: dict[str, list[float]] = defaultdict(list)
    scenario_guardian: dict[str, Counter] = defaultdict(Counter)
    scenario_model_scores: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))

    for record in records:
        scenario = record.get("scenario_annotation") or "unknown"
        if record.get("guardian_decision"):
            scenario_guardian[scenario][record["guardian_decision"]] += 1
        for model_id, model_result in (record.get("model_results") or {}).items():
            if model_result.get("executed") and model_result.get("latency_ms") is not None:
                model_executions[model_id].append(float(model_result["latency_ms"]))
            raw = model_result.get("raw_model_score")
            if raw is not None:
                scenario_model_scores[scenario][model_id].append(float(raw))

    def scenario_score_summary() -> dict[str, Any]:
        output = {}
        for scenario, model_map in scenario_model_scores.items():
            output[scenario] = {}
            for model_id, values in model_map.items():
                output[scenario][model_id] = {
                    "count": len(values),
                    "mean": sum(values) / len(values) if values else None,
                    "minimum": min(values) if values else None,
                    "maximum": max(values) if values else None,
                }
        return output

    return {
        "events_recorded": len(records),
        "successful_predictions": sum(bool(record.get("prediction_succeeded")) for record in records),
        "rejected_events": sum(bool(record.get("processing_error")) for record in records),
        "guardian_counts": dict(guardian_counts),
        "scenario_counts": dict(scenario_counts),
        "scenario_guardian_counts": {key: dict(value) for key, value in scenario_guardian.items()},
        "latency_ms": {
            "mean": sum(latencies) / len(latencies) if latencies else None,
            "median": median(latencies) if latencies else None,
            "p95": percentile(latencies, 95),
            "maximum": max(latencies) if latencies else None,
        },
        "per_model_latency_ms": {
            model_id: {
                "count": len(values),
                "mean": sum(values) / len(values) if values else None,
            }
            for model_id, values in model_executions.items()
        },
        "scenario_model_score_summary": scenario_score_summary(),
        "synthetic_scenario_detection_rate": None,
        "synthetic_normal_false_alert_rate": None,
        "definition": {
            "synthetic_scenario_detection_rate": "Not applicable without independent fraud ground truth.",
            "synthetic_normal_false_alert_rate": "Not applicable until synthetic scenario labels are compared with Guardian output; current report is descriptive.",
        },
    }
