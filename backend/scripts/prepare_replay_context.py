"""Prepare one causal replay context from the recovered AMLSim source data."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "FraudShield_Training_Evidence"
CUTOFF = pd.Timestamp("2017-06-07T00:00:00Z")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--transaction-id", required=True)
    parser.add_argument("--context-id")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    seed = int(args.seed)
    transaction_id = str(args.transaction_id)
    accounts_path = EVIDENCE / "02_source_data" / "accounts_all_seeds.csv"
    transactions_path = EVIDENCE / "02_source_data" / "transactions_all_seeds.csv"
    split_path = EVIDENCE / "03_sampling_ids" / "transaction_split_ids_v5_v7.csv"

    accounts = pd.read_csv(accounts_path)
    transactions = pd.read_csv(transactions_path)
    split_ids = pd.read_csv(split_path, usecols=["transaction_id", "simulation_seed", "split_role", "prediction_period"])

    if set(split_ids["simulation_seed"].astype(int)) != {11, 23, 37, 42, 51, 73, 97}:
        raise RuntimeError("Unexpected recovered split seeds")
    target_row = transactions.loc[transactions["transaction_id"].astype(str) == transaction_id]
    if len(target_row) != 1:
        raise RuntimeError("Target transaction ID must exist exactly once")
    target = target_row.iloc[0]
    if int(target["simulation_seed"]) != seed:
        raise RuntimeError("Target transaction does not belong to the requested seed")

    split_row = split_ids.loc[split_ids["transaction_id"].astype(str) == transaction_id]
    if len(split_row) != 1:
        raise RuntimeError("Target transaction is missing from split manifest")
    split_role = str(split_row.iloc[0]["split_role"])
    target_timestamp = pd.Timestamp(target["timestamp"]).tz_convert("UTC")
    if target_timestamp.tzinfo is None:
        raise RuntimeError("Target transaction timestamp must be timezone-aware")

    seed_accounts = accounts.loc[accounts["simulation_seed"].astype(int) == seed, ["account_id", "initial_deposit"]].copy()
    if seed_accounts["account_id"].duplicated().any():
        raise RuntimeError("Seed account IDs are duplicated")
    seed_transactions = transactions.loc[
        (transactions["simulation_seed"].astype(int) == seed)
        & (pd.to_datetime(transactions["timestamp"], utc=True) < target_timestamp)
    ].copy()
    if target_timestamp >= CUTOFF:
        # Post-cutoff replay remains causal: no target row and no future rows.
        seed_transactions = seed_transactions.loc[
            pd.to_datetime(seed_transactions["timestamp"], utc=True) < target_timestamp
        ].copy()
    seed_transactions = seed_transactions[
        ["transaction_id", "sender_account_id", "receiver_account_id", "amount", "timestamp", "simulation_seed", "split_role"]
    ].copy()

    context_id = args.context_id or f"amlsim_seed{seed}_{transaction_id}"
    output = args.output or (ROOT / "training_outputs" / "replay_contexts" / f"{context_id}.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "context_id": context_id,
        "source": "FraudShield_Training_Evidence",
        "simulation_seed": seed,
        "split_role": split_role,
        "context_cutoff": CUTOFF.isoformat(),
        "reference_timestamp": target_timestamp.isoformat(),
        "target_transaction": {
            "transaction_id": transaction_id,
            "timestamp": target_timestamp.isoformat(),
            "sender_account_id": str(target["sender_account_id"]),
            "receiver_account_id": str(target["receiver_account_id"]),
            "amount": float(target["amount"]),
        },
        "source_transaction_dataset_sha256": sha256(transactions_path),
        "source_accounts_dataset_sha256": sha256(accounts_path),
        "accounts": seed_accounts.to_dict(orient="records"),
        "transactions": seed_transactions.to_dict(orient="records"),
    }
    output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps({
        "status": "READY",
        "context_id": context_id,
        "output": str(output),
        "account_rows": len(seed_accounts),
        "historical_transaction_rows": len(seed_transactions),
        "target_transaction": transaction_id,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
