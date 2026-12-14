"""Read-only runtime validation for FraudShield's five model artifacts.

Usage from the project root::

    python -m scripts.validate_models

The command never writes or replaces artifacts. It reports artifact hashes and
loader status separately from training metrics and replay readiness.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.inference.artifact_validation import run_loader_smoke


def main() -> int:
    loaders = {}
    for model_id, module_name, class_name in [
        ("xgboost_transaction", "backend.app.models.xgboost_transaction", "XGBoostTransactionModel"),
        ("extra_trees_account", "backend.app.models.account_extra_trees", "ExtraTreesAccountModel"),
        ("graphsage_node", "backend.app.models.graphsage_node", "GraphSAGENodeModel"),
        ("graphsage_edge", "backend.app.models.graphsage_edge", "GraphSAGEEdgeModel"),
        ("isolation_forest", "backend.app.models.isolation_forest", "IsolationForestTransactionModel"),
    ]:
        try:
            module = __import__(module_name, fromlist=[class_name])
            loaders[model_id] = getattr(module, class_name)
        except Exception as exc:
            def failed(_path, error=f"{type(exc).__name__}: {exc}"):
                raise RuntimeError(error)
            loaders[model_id] = failed
    results = run_loader_smoke(ROOT / "artifacts", loaders)
    print(json.dumps(results, indent=2, sort_keys=True, default=str))
    return 1 if any(item.status == "BLOCKED" for item in results.values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
