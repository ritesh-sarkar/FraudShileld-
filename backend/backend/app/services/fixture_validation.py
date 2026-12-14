"""Read-only validation for the precomputed demo data contract.

The demo package intentionally serves stored AMLSim fixture rows. This module
checks that those rows are safe to expose through the existing routes without
rewriting source files or registering them as replay context.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any

import pandas as pd


TRANSACTION_REQUIRED_COLUMNS = {
    "transaction_id", "simulation_seed", "timestamp", "sender_account_id",
    "receiver_account_id", "amount", "xgb_rank_risk", "edge_rank_risk",
    "account_rank_risk", "anomaly_rank_risk", "fusion_risk", "prototype_decision",
}
ACCOUNT_REQUIRED_COLUMNS = {"account_id", "simulation_seed", "is_sar_member", "account_risk_score"}
DECISIONS = {"ALLOW", "VERIFY", "HOLD"}


@dataclass(frozen=True)
class FixtureValidation:
    """Structured, JSON-safe validation result for demo fixtures."""

    status: str
    checks: dict[str, bool] = field(default_factory=dict)
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "checks": dict(self.checks),
            "errors": list(self.errors),
            "warnings": list(self.warnings),
        }


def _required_columns(frame: pd.DataFrame, required: set[str], label: str, errors: list[str], checks: dict[str, bool]) -> None:
    missing = sorted(required - set(frame.columns))
    checks[f"{label}_required_columns"] = not missing
    if missing:
        errors.append(f"{label} fixture is missing columns: {missing}")


def _finite_column(frame: pd.DataFrame, column: str, label: str, errors: list[str], checks: dict[str, bool]) -> None:
    if column not in frame.columns:
        return
    values = pd.to_numeric(frame[column], errors="coerce")
    valid = bool(values.notna().all() and values.map(math.isfinite).all())
    checks[f"{label}_{column}_finite"] = valid
    if not valid:
        errors.append(f"{label}.{column} contains missing or non-finite values")


def _bounded_column(frame: pd.DataFrame, column: str, label: str, errors: list[str], checks: dict[str, bool]) -> None:
    if column not in frame.columns:
        return
    values = pd.to_numeric(frame[column], errors="coerce")
    valid = bool(values.notna().all() and values.map(math.isfinite).all() and values.between(0.0, 1.0).all())
    checks[f"{label}_{column}_bounded"] = valid
    if not valid:
        errors.append(f"{label}.{column} must contain finite values in the range 0..1")


def validate_demo_frames(transactions: pd.DataFrame, accounts: pd.DataFrame, overview: dict[str, Any]) -> FixtureValidation:
    """Validate copied demo frames and overview without modifying them."""
    errors: list[str] = []
    warnings: list[str] = []
    checks: dict[str, bool] = {}

    _required_columns(transactions, TRANSACTION_REQUIRED_COLUMNS, "transactions", errors, checks)
    _required_columns(accounts, ACCOUNT_REQUIRED_COLUMNS, "accounts", errors, checks)

    if "transaction_id" in transactions:
        values = transactions["transaction_id"].astype(str)
        valid = bool(values.str.strip().ne("").all() and values.is_unique)
        checks["transactions_ids_unique_non_blank"] = valid
        if not valid:
            errors.append("transactions.transaction_id must be unique and non-blank")
    if "account_id" in accounts:
        values = accounts["account_id"].astype(str)
        valid = bool(values.str.strip().ne("").all() and values.is_unique)
        checks["accounts_ids_unique_non_blank"] = valid
        if not valid:
            errors.append("accounts.account_id must be unique and non-blank")

    if "timestamp" in transactions:
        timestamps = pd.to_datetime(transactions["timestamp"], utc=True, errors="coerce")
        valid = bool(timestamps.notna().all())
        checks["transactions_timestamps_parseable"] = valid
        if not valid:
            errors.append("transactions.timestamp contains invalid values")

    for column in ("amount", "xgb_rank_risk", "edge_rank_risk", "account_rank_risk", "anomaly_rank_risk", "fusion_risk"):
        _finite_column(transactions, column, "transactions", errors, checks)
    if "amount" in transactions:
        amounts = pd.to_numeric(transactions["amount"], errors="coerce")
        valid = bool(amounts.notna().all() and (amounts >= 0).all())
        checks["transactions_amounts_non_negative"] = valid
        if not valid:
            errors.append("transactions.amount must be finite and non-negative")
    for column in ("xgb_rank_risk", "edge_rank_risk", "account_rank_risk", "anomaly_rank_risk", "fusion_risk"):
        _bounded_column(transactions, column, "transactions", errors, checks)

    if "prototype_decision" in transactions:
        decisions = transactions["prototype_decision"].astype(str).str.upper()
        valid = bool(decisions.isin(DECISIONS).all())
        checks["transactions_decisions_supported"] = valid
        if not valid:
            errors.append("transactions.prototype_decision contains an unsupported decision")

    if {"simulation_seed", "sender_account_id", "receiver_account_id"}.issubset(transactions.columns):
        tx_seed = "seed" + transactions["simulation_seed"].astype(str)
        sender_seed = transactions["sender_account_id"].astype(str).str.split("::", n=1).str[0]
        receiver_seed = transactions["receiver_account_id"].astype(str).str.split("::", n=1).str[0]
        valid = bool((tx_seed == sender_seed).all() and (tx_seed == receiver_seed).all())
        checks["transactions_account_seed_prefixes_match"] = valid
        if not valid:
            errors.append("transaction account IDs do not match their simulation seeds")
        if "account_id" in accounts:
            account_ids = set(accounts["account_id"].astype(str))
            endpoints = set(transactions["sender_account_id"].astype(str)) | set(transactions["receiver_account_id"].astype(str))
            valid = endpoints.issubset(account_ids)
            checks["transactions_account_references_resolve"] = valid
            if not valid:
                errors.append("transaction sender/receiver references do not resolve to account rows")

    _bounded_column(accounts, "account_risk_score", "accounts", errors, checks)
    if {"simulation_seed", "account_id"}.issubset(accounts.columns):
        seeds = "seed" + accounts["simulation_seed"].astype(str)
        prefixes = accounts["account_id"].astype(str).str.split("::", n=1).str[0]
        valid = bool((seeds == prefixes).all())
        checks["accounts_seed_prefixes_match"] = valid
        if not valid:
            errors.append("account IDs do not match their simulation seeds")

    overview_valid = isinstance(overview, dict) and {"project", "environment", "model_status", "decision_counts"}.issubset(overview)
    checks["overview_required_structure"] = overview_valid
    if not overview_valid:
        errors.append("overview is missing required project, environment, model_status, or decision_counts fields")

    if "is_sar_member" in accounts:
        checks["evaluation_label_present_only_in_internal_fixture"] = True
    else:
        warnings.append("account fixture has no is_sar_member column; label-exposure check is not applicable")

    return FixtureValidation(
        status="PASS" if not errors else "BLOCKED",
        checks=checks,
        errors=tuple(errors),
        warnings=tuple(warnings),
    )
