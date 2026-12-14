"""Validated context contracts for replay and live inference.

The existing feature builders require a complete historical snapshot.  This
module makes that requirement explicit and refuses to fabricate missing account
or event state.  Context providers are intentionally small so a database/event
store can replace the in-memory implementation later.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
import threading
from typing import Iterable, Protocol
import json
import hashlib
import sqlite3
from pathlib import Path

import pandas as pd

REQUIRED_TRANSACTION_COLUMNS = {
    "transaction_id",
    "sender_account_id",
    "receiver_account_id",
    "amount",
    "timestamp",
    "simulation_seed",
    "split_role",
}
REQUIRED_ACCOUNT_COLUMNS = {"account_id", "initial_deposit"}


class ContextError(ValueError):
    """Raised when a context cannot safely support causal inference."""


@dataclass(frozen=True)
class PredictionEvent:
    transaction_id: str
    timestamp: pd.Timestamp
    sender_account_id: str
    receiver_account_id: str
    amount: float

    def __post_init__(self) -> None:
        if not str(self.transaction_id).strip():
            raise ContextError("transaction_id must not be empty")
        if not str(self.sender_account_id).strip() or not str(self.receiver_account_id).strip():
            raise ContextError("sender_account_id and receiver_account_id must not be empty")
        ts = pd.Timestamp(self.timestamp)
        if ts.tzinfo is None:
            raise ContextError("timestamp must include a timezone")
        amount = float(self.amount)
        if amount < 0 or not pd.notna(amount) or not math.isfinite(amount):
            raise ContextError("amount must be a finite non-negative number")
        object.__setattr__(self, "timestamp", ts.tz_convert("UTC"))
        object.__setattr__(self, "amount", amount)

    def as_frame(self, simulation_seed: int, split_role: str = "inference") -> pd.DataFrame:
        return pd.DataFrame(
            [
                {
                    "transaction_id": self.transaction_id,
                    "simulation_seed": simulation_seed,
                    "timestamp": self.timestamp,
                    "sender_account_id": self.sender_account_id,
                    "receiver_account_id": self.receiver_account_id,
                    "amount": self.amount,
                    "split_role": split_role,
                }
            ]
        )


@dataclass(frozen=True)
class AccountContext:
    account_id: str
    initial_deposit: float

    def __post_init__(self) -> None:
        if not str(self.account_id).strip():
            raise ContextError("account_id must not be empty")
        deposit = float(self.initial_deposit)
        if deposit < 0 or not pd.notna(deposit) or not math.isfinite(deposit):
            raise ContextError("initial_deposit must be finite and non-negative")
        object.__setattr__(self, "initial_deposit", deposit)


@dataclass
class ContextSnapshot:
    """An immutable-by-convention causal snapshot used for one prediction."""

    context_id: str
    accounts: pd.DataFrame
    transactions: pd.DataFrame
    simulation_seed: int
    reference_timestamp: pd.Timestamp | None = None
    source: str = "replay"
    completeness: str = "COMPLETE"
    warnings: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        # Model feature builders use string account IDs in graph lookups. Keep
        # one canonical representation at the context boundary.
        self.accounts = self.accounts.copy()
        self.transactions = self.transactions.copy()
        if "account_id" in self.accounts.columns:
            self.accounts["account_id"] = self.accounts["account_id"].astype(str)
        for column in ("transaction_id", "sender_account_id", "receiver_account_id"):
            if column in self.transactions.columns:
                self.transactions[column] = self.transactions[column].astype(str)
        if self.reference_timestamp is not None:
            self.reference_timestamp = pd.Timestamp(self.reference_timestamp).tz_convert("UTC")

    def validate_for(self, event: PredictionEvent) -> None:
        missing_accounts = REQUIRED_ACCOUNT_COLUMNS - set(self.accounts.columns)
        if missing_accounts:
            raise ContextError(f"context is missing account columns: {sorted(missing_accounts)}")
        missing_transactions = REQUIRED_TRANSACTION_COLUMNS - set(self.transactions.columns)
        if missing_transactions:
            raise ContextError(f"context is missing transaction columns: {sorted(missing_transactions)}")
        if self.accounts["account_id"].astype(str).duplicated().any():
            raise ContextError("context contains duplicate account IDs")
        deposits = pd.to_numeric(self.accounts["initial_deposit"], errors="coerce")
        if deposits.isna().any() or not deposits.map(math.isfinite).all() or (deposits < 0).any():
            raise ContextError("context contains missing or invalid initial deposits")
        tx = self.transactions.copy()
        tx["timestamp"] = pd.to_datetime(tx["timestamp"], utc=True, errors="coerce")
        if tx["timestamp"].isna().any():
            raise ContextError("context contains invalid transaction timestamps")
        if tx["transaction_id"].astype(str).duplicated().any():
            raise ContextError("context contains duplicate transaction IDs")
        amounts = pd.to_numeric(tx["amount"], errors="coerce")
        if amounts.isna().any() or not amounts.map(math.isfinite).all() or (amounts < 0).any():
            raise ContextError("context contains missing or invalid transaction amounts")
        # A context is causal: future rows and the prediction event itself may
        # not be used as historical state.  Same-time rows are also excluded
        # by the existing feature builder's strict cutoff semantics.
        if (tx["timestamp"] >= event.timestamp).any():
            raise ContextError("context contains future or same-time transactions")
        if not (tx["simulation_seed"].astype(str) == str(self.simulation_seed)).all():
            raise ContextError("context contains transactions from another simulation seed")
        ids = set(self.accounts["account_id"].astype(str))
        endpoints = set(tx["sender_account_id"].astype(str)) | set(tx["receiver_account_id"].astype(str))
        endpoints |= {event.sender_account_id, event.receiver_account_id}
        missing_ids = sorted(endpoints - ids)
        if missing_ids:
            raise ContextError(f"context has no account rows for: {missing_ids[:10]}")
        if self.reference_timestamp is not None:
            reference = pd.Timestamp(self.reference_timestamp)
            if reference.tzinfo is None:
                raise ContextError("reference_timestamp must include a timezone")
            if reference.tz_convert("UTC") < event.timestamp:
                raise ContextError("reference_timestamp must not precede the prediction event")

    def feature_transactions(self, event: PredictionEvent) -> pd.DataFrame:
        self.validate_for(event)
        history = self.transactions.copy()
        history["timestamp"] = pd.to_datetime(history["timestamp"], utc=True)
        target = event.as_frame(self.simulation_seed)
        return pd.concat([history, target], ignore_index=True)


class ContextProvider(Protocol):
    def resolve(self, context_id: str) -> ContextSnapshot | None: ...


class InMemoryContextProvider:
    """Explicit replay-only provider used by tests and trusted local fixtures."""

    def __init__(self, snapshots: Iterable[ContextSnapshot] = ()) -> None:
        self._snapshots = {snapshot.context_id: snapshot for snapshot in snapshots}

    def resolve(self, context_id: str) -> ContextSnapshot | None:
        return self._snapshots.get(str(context_id))

    def add(self, snapshot: ContextSnapshot) -> None:
        self._snapshots[snapshot.context_id] = snapshot


class TrustedContextRegistry:
    """Process-local registry for explicitly registered trusted replay contexts."""

    def __init__(self) -> None:
        self._snapshots: dict[str, ContextSnapshot] = {}
        self._live_provider: LiveInMemoryStateProvider | None = None

    def bind_live_provider(self, provider: "LiveInMemoryStateProvider") -> None:
        self._live_provider = provider

    def register(self, snapshot: ContextSnapshot) -> None:
        if not isinstance(snapshot, ContextSnapshot):
            raise ContextError("trusted replay registration requires a ContextSnapshot")
        self._snapshots[snapshot.context_id] = snapshot

    def resolve(self, context_id: str) -> ContextSnapshot | None:
        return self._snapshots.get(str(context_id))

    def resolve_for(self, context_id: str, event: PredictionEvent) -> ContextSnapshot | None:
        snapshot = self.resolve(context_id)
        if snapshot is not None:
            snapshot.validate_for(event)
            return snapshot
        if self._live_provider is not None:
            return self._live_provider.resolve_for(context_id, event)
        return None

    def unregister(self, context_id: str) -> None:
        self._snapshots.pop(str(context_id), None)

    def registered_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._snapshots))


class LiveInMemoryStateProvider:
    """Minimal prototype LIVE state provider; not distributed or durable."""

    def __init__(self) -> None:
        self.accounts: dict[str, dict[str, float]] = {}
        self.transactions: dict[str, dict[str, Any]] = {}
        self.context_id: str | None = None
        self.initialized: bool = False
        self.simulation_seed: int = 0
        self.reference_timestamp: pd.Timestamp | None = None
        self._lock = threading.RLock()

    def lock(self):
        return self._lock

    def account_count(self) -> int:
        with self._lock:
            return len(self.accounts)

    def transaction_count(self) -> int:
        with self._lock:
            return len(self.transactions)

    def reset(self) -> None:
        with self._lock:
            self.accounts.clear()
            self.transactions.clear()
            self.context_id = None
            self.initialized = False
            self.simulation_seed = 0
            self.reference_timestamp = None

    def initialize(self, context_id: str, accounts: Iterable[dict[str, Any]], simulation_seed: int = 42) -> None:
        with self._lock:
            context_id = str(context_id).strip()
            if not context_id:
                raise ContextError("live context_id must not be blank")
            if self.initialized:
                raise ContextError("live provider is already initialized")
            if int(simulation_seed) < 0:
                raise ContextError("live simulation_seed must be non-negative")
            temp_accounts: dict[str, dict[str, float]] = {}
            for account in accounts:
                account_id = str(account["account_id"]).strip()
                initial_deposit = float(account["initial_deposit"])
                if not account_id or initial_deposit < 0 or not math.isfinite(initial_deposit):
                    raise ContextError("invalid live account state")
                if account_id in temp_accounts:
                    raise ContextError("duplicate live account ID")
                temp_accounts[account_id] = {"account_id": account_id, "initial_deposit": initial_deposit}
            if not temp_accounts:
                raise ContextError("live provider requires at least one account")
            self.accounts = temp_accounts
            self.transactions = {}
            self.context_id = context_id
            self.initialized = True
            self.simulation_seed = int(simulation_seed)

    def resolve_for(self, context_id: str, event: PredictionEvent) -> ContextSnapshot | None:
        with self._lock:
            if not self.initialized or str(context_id) != self.context_id:
                return None
            return self.snapshot(context_id, event.timestamp)

    def upsert_accounts(self, accounts: Iterable[dict[str, Any]]) -> None:
        with self._lock:
            for account in accounts:
                account_id = str(account["account_id"]).strip()
                initial_deposit = float(account["initial_deposit"])
                if not account_id or initial_deposit < 0 or not math.isfinite(initial_deposit):
                    raise ContextError("invalid live account state")
                self.accounts[account_id] = {"account_id": account_id, "initial_deposit": initial_deposit}

    def validate_event(self, event: dict[str, Any]) -> str:
        with self._lock:
            if not self.initialized and not self.accounts:
                raise ContextError("LIVE context is not initialized")
            transaction_id = str(event["transaction_id"]).strip()
            timestamp = pd.Timestamp(event["timestamp"])
            if not transaction_id:
                raise ContextError("live event transaction_id must not be empty")
            if timestamp.tzinfo is None:
                raise ContextError("live event timestamp must include a timezone")
            timestamp = timestamp.tz_convert("UTC")
            if transaction_id in self.transactions:
                raise ContextError("duplicate live transaction ID")
            sender = str(event["sender_account_id"]).strip()
            receiver = str(event["receiver_account_id"]).strip()
            amount = float(event["amount"])
            if sender not in self.accounts or receiver not in self.accounts:
                raise ContextError("live event references unknown account")
            if amount < 0 or not math.isfinite(amount):
                raise ContextError("live event amount must be finite and non-negative")
            for existing in self.transactions.values():
                existing_timestamp = pd.Timestamp(existing["timestamp"])
                if existing_timestamp >= timestamp:
                    raise ContextError("live event arrives out of timestamp order or at a duplicate timestamp")
            return transaction_id

    def insert_event(self, event: dict[str, Any]) -> str:
        with self._lock:
            transaction_id = self.validate_event(event)
            timestamp = pd.Timestamp(event["timestamp"]).tz_convert("UTC")
            sender = str(event["sender_account_id"]).strip()
            receiver = str(event["receiver_account_id"]).strip()
            amount = float(event["amount"])
            row = {
                "transaction_id": transaction_id,
                "timestamp": timestamp,
                "sender_account_id": sender,
                "receiver_account_id": receiver,
                "amount": amount,
                "simulation_seed": int(event.get("simulation_seed", self.simulation_seed)),
                "split_role": "live",
            }
            self.transactions[transaction_id] = row
            return transaction_id

    def snapshot(self, context_id: str, reference_timestamp: pd.Timestamp | None = None) -> ContextSnapshot:
        with self._lock:
            if not self.accounts:
                raise ContextError("live state has no accounts")
            accounts = pd.DataFrame(list(self.accounts.values()))
            transactions = pd.DataFrame(list(self.transactions.values()))
            if transactions.empty:
                transactions = pd.DataFrame(columns=["transaction_id", "sender_account_id", "receiver_account_id", "amount", "timestamp", "simulation_seed", "split_role"])
            return ContextSnapshot(
                context_id=context_id,
                accounts=accounts,
                transactions=transactions,
                simulation_seed=self.simulation_seed,
                reference_timestamp=pd.Timestamp(reference_timestamp).tz_convert("UTC") if reference_timestamp is not None else self.reference_timestamp,
            )


class SQLiteLiveStateProvider:
    """Durable SQLite prototype for incremental LIVE simulation state."""

    def __init__(self, database_path: str | Path) -> None:
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.initialized = False
        self.context_id: str | None = None
        self.simulation_seed = 0
        self.reference_timestamp: pd.Timestamp | None = None
        self._initialize()

    def lock(self):
        return self._lock

    def account_count(self) -> int:
        with self._lock:
            if not self.initialized or self.context_id is None:
                return 0
            with self._connect() as connection:
                row = connection.execute(
                    "SELECT COUNT(*) AS count FROM live_accounts WHERE context_id = ?",
                    (self.context_id,),
                ).fetchone()
            return int(row["count"] if row is not None else 0)

    def transaction_count(self) -> int:
        with self._lock:
            if not self.initialized or self.context_id is None:
                return 0
            with self._connect() as connection:
                row = connection.execute(
                    "SELECT COUNT(*) AS count FROM live_transactions WHERE context_id = ?",
                    (self.context_id,),
                ).fetchone()
            return int(row["count"] if row is not None else 0)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.database_path), timeout=5)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        with self._lock:
            with self._connect() as connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS live_context (
                        context_id TEXT PRIMARY KEY,
                        simulation_seed INTEGER NOT NULL,
                        reference_timestamp TEXT
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS live_accounts (
                        context_id TEXT NOT NULL,
                        account_id TEXT NOT NULL,
                        initial_deposit REAL NOT NULL,
                        PRIMARY KEY (context_id, account_id)
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS live_transactions (
                        context_id TEXT NOT NULL,
                        transaction_id TEXT PRIMARY KEY,
                        timestamp TEXT NOT NULL,
                        sender_account_id TEXT NOT NULL,
                        receiver_account_id TEXT NOT NULL,
                        amount REAL NOT NULL,
                        simulation_seed INTEGER NOT NULL,
                        split_role TEXT NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE UNIQUE INDEX IF NOT EXISTS live_transaction_context_id
                    ON live_transactions(context_id, transaction_id)
                    """
                )
                row = connection.execute(
                    "SELECT context_id, simulation_seed, reference_timestamp FROM live_context LIMIT 1"
                ).fetchone()
                if row is not None:
                    self.context_id = str(row["context_id"])
                    self.simulation_seed = int(row["simulation_seed"])
                    self.initialized = True
                    self.reference_timestamp = (
                        pd.Timestamp(row["reference_timestamp"]).tz_convert("UTC")
                        if row["reference_timestamp"] is not None
                        else None
                    )

    def reset(self) -> None:
        with self._lock:
            with self._connect() as connection:
                context_id = self.context_id
                if context_id is not None:
                    connection.execute("DELETE FROM live_transactions WHERE context_id = ?", (context_id,))
                    connection.execute("DELETE FROM live_accounts WHERE context_id = ?", (context_id,))
                connection.execute("DELETE FROM live_context")
            self.context_id = None
            self.simulation_seed = 0
            self.initialized = False
            self.reference_timestamp = None

    def initialize(self, context_id: str, accounts: Iterable[dict[str, Any]], simulation_seed: int = 42) -> None:
        with self._lock:
            context_id = str(context_id).strip()
            if not context_id:
                raise ContextError("live context_id must not be blank")
            if self.initialized:
                raise ContextError("live provider is already initialized")
            if int(simulation_seed) < 0:
                raise ContextError("live simulation_seed must be non-negative")
            normalized: dict[str, float] = {}
            for account in accounts:
                account_id = str(account["account_id"]).strip()
                initial_deposit = float(account["initial_deposit"])
                if not account_id or initial_deposit < 0 or not math.isfinite(initial_deposit):
                    raise ContextError("invalid live account state")
                if account_id in normalized:
                    raise ContextError("duplicate live account ID")
                normalized[account_id] = initial_deposit
            if not normalized:
                raise ContextError("live provider requires at least one account")
            with self._connect() as connection:
                connection.execute(
                    "INSERT INTO live_context(context_id, simulation_seed, reference_timestamp) VALUES (?, ?, NULL)",
                    (context_id, int(simulation_seed)),
                )
                connection.executemany(
                    "INSERT INTO live_accounts(context_id, account_id, initial_deposit) VALUES (?, ?, ?)",
                    [(context_id, account_id, deposit) for account_id, deposit in normalized.items()],
                )
            self.context_id = context_id
            self.simulation_seed = int(simulation_seed)
            self.initialized = True
            self.reference_timestamp = None

    def upsert_accounts(self, accounts: Iterable[dict[str, Any]]) -> None:
        if not self.initialized or self.context_id is None:
            raise ContextError("LIVE context is not initialized")
        rows = []
        for account in accounts:
            account_id = str(account["account_id"]).strip()
            initial_deposit = float(account["initial_deposit"])
            if not account_id or initial_deposit < 0 or not math.isfinite(initial_deposit):
                raise ContextError("invalid live account state")
            rows.append((self.context_id, account_id, initial_deposit))
        with self._connect() as connection:
            connection.executemany(
                """
                INSERT INTO live_accounts(context_id, account_id, initial_deposit)
                VALUES (?, ?, ?)
                ON CONFLICT(context_id, account_id)
                DO UPDATE SET initial_deposit=excluded.initial_deposit
                """,
                rows,
            )

    def _accounts(self) -> dict[str, dict[str, float]]:
        if not self.initialized or self.context_id is None:
            return {}
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT account_id, initial_deposit FROM live_accounts WHERE context_id = ?",
                (self.context_id,),
            ).fetchall()
        return {
            str(row["account_id"]): {
                "account_id": str(row["account_id"]),
                "initial_deposit": float(row["initial_deposit"]),
            }
            for row in rows
        }

    def validate_event(self, event: dict[str, Any]) -> str:
        if not self.initialized:
            raise ContextError("LIVE context is not initialized")
        transaction_id = str(event["transaction_id"]).strip()
        timestamp = pd.Timestamp(event["timestamp"])
        if not transaction_id:
            raise ContextError("live event transaction_id must not be empty")
        if timestamp.tzinfo is None:
            raise ContextError("timestamp must include a timezone")
        timestamp = timestamp.tz_convert("UTC")
        sender = str(event["sender_account_id"]).strip()
        receiver = str(event["receiver_account_id"]).strip()
        amount = float(event["amount"])
        accounts = self._accounts()
        if sender not in accounts or receiver not in accounts:
            raise ContextError("live event references unknown account")
        if amount < 0 or not math.isfinite(amount):
            raise ContextError("live event amount must be finite and non-negative")
        with self._connect() as connection:
            duplicate = connection.execute(
                "SELECT 1 FROM live_transactions WHERE context_id = ? AND transaction_id = ?",
                (self.context_id, transaction_id),
            ).fetchone()
            if duplicate is not None:
                raise ContextError("duplicate live transaction ID")
            latest = connection.execute(
                "SELECT timestamp FROM live_transactions WHERE context_id = ? ORDER BY timestamp DESC LIMIT 1",
                (self.context_id,),
            ).fetchone()
        if latest is not None:
            existing_timestamp = pd.Timestamp(latest["timestamp"]).tz_convert("UTC")
            if existing_timestamp >= timestamp:
                raise ContextError("live event arrives out of timestamp order or at a duplicate timestamp")
        return transaction_id

    def insert_event(self, event: dict[str, Any]) -> str:
        with self._lock:
            transaction_id = self.validate_event(event)
            timestamp = pd.Timestamp(event["timestamp"]).tz_convert("UTC")
            with self._connect() as connection:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO live_transactions
                    (context_id, transaction_id, timestamp, sender_account_id, receiver_account_id, amount, simulation_seed, split_role)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'live')
                    """,
                    (
                        self.context_id,
                        transaction_id,
                        timestamp.isoformat(),
                        str(event["sender_account_id"]),
                        str(event["receiver_account_id"]),
                        float(event["amount"]),
                        int(event.get("simulation_seed", self.simulation_seed)),
                    ),
                )
            return transaction_id

    def resolve_for(self, context_id: str, event: PredictionEvent) -> ContextSnapshot | None:
        with self._lock:
            if not self.initialized or str(context_id) != self.context_id:
                return None
            return self.snapshot(context_id, event.timestamp)

    def snapshot(self, context_id: str, reference_timestamp: pd.Timestamp | None = None) -> ContextSnapshot:
        with self._lock:
            accounts = pd.DataFrame(list(self._accounts().values()))
            if accounts.empty:
                raise ContextError("live state has no accounts")
            with self._connect() as connection:
                rows = connection.execute(
                    """
                    SELECT transaction_id, timestamp, sender_account_id, receiver_account_id,
                           amount, simulation_seed, split_role
                    FROM live_transactions
                    WHERE context_id = ?
                    ORDER BY timestamp
                    """,
                    (context_id,),
                ).fetchall()
            transactions = pd.DataFrame([dict(row) for row in rows])
            if transactions.empty:
                transactions = pd.DataFrame(
                    columns=["transaction_id", "sender_account_id", "receiver_account_id", "amount", "timestamp", "simulation_seed", "split_role"]
                )
            return ContextSnapshot(
                context_id=context_id,
                accounts=accounts,
                transactions=transactions,
                simulation_seed=self.simulation_seed,
                reference_timestamp=pd.Timestamp(reference_timestamp).tz_convert("UTC") if reference_timestamp is not None else self.reference_timestamp,
            )


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_trusted_replay_context_file(path: Path, evidence_root: Path) -> ContextSnapshot:
    """Load an explicitly configured, integrity-checked replay context."""
    path = Path(path)
    evidence_root = Path(evidence_root)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContextError(f"trusted replay context is invalid: {type(exc).__name__}") from exc

    seed = int(payload["simulation_seed"])
    if seed not in {11, 23, 37, 42, 51, 73, 97}:
        raise ContextError("trusted replay context has an invalid simulation seed")
    split_role = str(payload["split_role"])
    role_seeds = {
        "train": {11, 23, 37, 42},
        "validation": {51},
        "test": {73, 97},
    }
    if seed not in role_seeds.get(split_role, set()):
        raise ContextError("trusted replay context seed/split role mismatch")

    transactions_path = evidence_root / "02_source_data" / "transactions_all_seeds.csv"
    accounts_path = evidence_root / "02_source_data" / "accounts_all_seeds.csv"
    if not transactions_path.is_file() or not accounts_path.is_file():
        raise ContextError("trusted replay context source data is unavailable")
    if _file_sha256(transactions_path) != payload["source_transaction_dataset_sha256"]:
        raise ContextError("trusted replay context transaction dataset fingerprint mismatch")
    if _file_sha256(accounts_path) != payload["source_accounts_dataset_sha256"]:
        raise ContextError("trusted replay context account dataset fingerprint mismatch")

    accounts = pd.DataFrame(payload["accounts"])
    transactions = pd.DataFrame(payload["transactions"])
    if accounts.empty:
        raise ContextError("trusted replay context has no accounts")
    if transactions.empty:
        transactions = pd.DataFrame(
            columns=["transaction_id", "sender_account_id", "receiver_account_id", "amount", "timestamp", "simulation_seed", "split_role"]
        )

    target = payload["target_transaction"]
    target_timestamp = pd.Timestamp(target["timestamp"]).tz_convert("UTC")
    target_id = str(target["transaction_id"])
    if transactions["transaction_id"].astype(str).eq(target_id).any():
        raise ContextError("trusted replay context contains the target transaction")
    timestamps = pd.to_datetime(transactions["timestamp"], utc=True, errors="coerce")
    if timestamps.isna().any() or (timestamps >= target_timestamp).any():
        raise ContextError("trusted replay context contains future or same-time transactions")
    if not transactions.empty and not (transactions["simulation_seed"].astype(int) == seed).all():
        raise ContextError("trusted replay context contains another simulation seed")

    snapshot = ContextSnapshot(
        context_id=str(payload["context_id"]),
        accounts=accounts,
        transactions=transactions,
        simulation_seed=seed,
        reference_timestamp=pd.Timestamp(payload["reference_timestamp"]).tz_convert("UTC"),
        source="trusted_replay_file",
        completeness="COMPLETE",
        warnings=["Causal replay context reconstructed from the recovered synthetic AMLSim source dataset."],
    )
    snapshot.validate_for(
        PredictionEvent(
            transaction_id=target_id,
            timestamp=target_timestamp,
            sender_account_id=str(target["sender_account_id"]),
            receiver_account_id=str(target["receiver_account_id"]),
            amount=float(target["amount"]),
        )
    )
    return snapshot
