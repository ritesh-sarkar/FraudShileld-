"""Fail-closed preflight and reproducible candidate-training entry point.

This script intentionally refuses to train from the package's held-out demo
tables.  Raw training sources, independent labels, and temporal split manifests
must be supplied before candidate training can run.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from datetime import datetime, timezone
import hashlib


ROOT = Path(__file__).resolve().parents[1]


def dataset_fingerprint(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=["all", "xgboost", "extra_trees", "graphsage_node", "graphsage_edge", "isolation_forest"], default="all")
    parser.add_argument("--train-data", type=Path)
    parser.add_argument("--validation-data", type=Path)
    parser.add_argument("--test-data", type=Path)
    parser.add_argument("--seed", type=int, default=73)
    parser.add_argument("--output", type=Path, default=ROOT / "training_outputs" / "candidates")
    args = parser.parse_args()

    required = [args.train_data, args.validation_data, args.test_data]
    if any(path is None for path in required):
        report = {
            "status": "BLOCKED",
            "reason": "Independent raw train, validation, and test datasets are required.",
            "held_out_demo_tables_are_not_training_sources": True,
            "requested_model": args.model,
            "seed": args.seed,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    else:
        missing = [str(path) for path in required if not path.is_file()]
        if missing:
            report = {
                "status": "BLOCKED",
                "reason": "Required dataset files are missing.",
                "missing": missing,
                "requested_model": args.model,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        else:
            report = {
                "status": "BLOCKED",
                "reason": "Raw split ingestion, label validation, and reproducible training implementations are not yet evidenced.",
                "requested_model": args.model,
                "seed": args.seed,
                "dataset_fingerprints": {
                    str(path): dataset_fingerprint(path) for path in required
                },
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

    args.output.mkdir(parents=True, exist_ok=True)
    report_path = args.output / "training_preflight.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
