"""Reads precomputed test-seed demo fixtures. No live bank connection."""
from pathlib import Path
import json
import math
from typing import Any

import pandas as pd

from backend.app.services.fixture_validation import validate_demo_frames


class DemoStore:
    def __init__(self, root: Path):
        self.demo_dir = root / 'demo_data'
        self.transactions = pd.read_csv(self.demo_dir / 'demo_transactions_all_test.csv')
        self.accounts = pd.read_csv(self.demo_dir / 'demo_account_risks.csv')
        self.overview = json.loads((self.demo_dir / 'dashboard_overview.json').read_text(encoding='utf-8'))
        self.fixture_validation = validate_demo_frames(self.transactions, self.accounts, self.overview)
        if self.fixture_validation.status != 'PASS':
            details = '; '.join(self.fixture_validation.errors[:3])
            raise ValueError(f'demo fixture validation failed: {details}')
        hold_amounts = pd.to_numeric(
            self.transactions.loc[
                self.transactions['prototype_decision'].astype(str).str.upper() == 'HOLD',
                'amount',
            ],
            errors='coerce',
        )
        self.amount_on_simulated_hold = float(hold_amounts.sum())

    @staticmethod
    def _json_safe(value: Any) -> Any:
        if isinstance(value, float) and not math.isfinite(value):
            return None
        if hasattr(value, 'item'):
            return DemoStore._json_safe(value.item())
        if hasattr(value, 'isoformat'):
            return value.isoformat()
        return value

    @classmethod
    def _safe_record(cls, record: dict[str, Any]) -> dict[str, Any]:
        return {key: cls._json_safe(value) for key, value in record.items()}

    def get_transactions(self, decision=None, search=None, limit=100):
        df = self.transactions.copy()
        if decision:
            normalized = str(decision).strip().upper()
            if normalized not in {'ALLOW', 'VERIFY', 'HOLD'}:
                return []
            df = df[df.prototype_decision.astype(str).str.upper() == normalized]
        if search:
            q = str(search).strip().lower()
            if q:
                mask = df.transaction_id.astype(str).str.lower().str.contains(q, regex=False)
                mask |= df.sender_account_id.astype(str).str.lower().str.contains(q, regex=False)
                mask |= df.receiver_account_id.astype(str).str.lower().str.contains(q, regex=False)
                df = df[mask]
        bounded_limit = max(1, min(int(limit), 500))
        return [self._safe_record(row) for row in df.head(bounded_limit).to_dict(orient='records')]

    def get_transaction(self, transaction_id):
        hit = self.transactions[self.transactions.transaction_id.astype(str) == str(transaction_id)]
        return None if hit.empty else self._safe_record(hit.iloc[0].to_dict())

    def get_account(self, account_id):
        hit = self.accounts[self.accounts.account_id.astype(str) == str(account_id)]
        return None if hit.empty else self._safe_record(hit.iloc[0].to_dict())

    def get_activity(self, range_name='24h'):
        df = self.transactions.copy()
        df['timestamp'] = pd.to_datetime(df['timestamp'], utc=True, errors='coerce')
        df = df[df['timestamp'].notna()].copy()
        if df.empty:
            return []
        range_hours = {'24h': 24, '7d': 24 * 7, '30d': 24 * 30}.get(str(range_name), 24)
        end = df['timestamp'].max()
        start = end - pd.Timedelta(hours=range_hours)
        df = df[(df['timestamp'] >= start) & (df['timestamp'] <= end)].copy()
        df['bucket'] = df['timestamp'].dt.floor('6h')
        grouped = df.groupby('bucket', sort=True).agg(
            total=('transaction_id', 'size'),
            fraudulent=('prototype_decision', lambda values: int(values.astype(str).isin(['HOLD', 'VERIFY']).sum())),
        ).reset_index()
        return [
            {
                'label': row['bucket'].strftime('%Y-%m-%d %H:%M'),
                'total': int(row['total']),
                'fraudulent': int(row['fraudulent']),
            }
            for _, row in grouped.iterrows()
        ]

    def get_notifications(self, limit=20):
        df = self.transactions.copy()
        if 'prototype_decision' not in df.columns:
            return []
        df = df[df['prototype_decision'].astype(str).isin(['VERIFY', 'HOLD'])].copy()
        if 'timestamp' in df.columns:
            df = df.sort_values('timestamp', ascending=False)
        bounded_limit = max(1, min(int(limit), 100))
        items = []
        for row in df.head(bounded_limit).to_dict(orient='records'):
            safe = self._safe_record(row)
            decision = str(safe.get('prototype_decision', 'VERIFY'))
            items.append({
                'id': f"notification-{safe.get('transaction_id')}",
                'title': 'HOLD review required' if decision == 'HOLD' else 'VERIFY review recommended',
                'message': f"{safe.get('transaction_id')} is a synthetic AMLSim demo transaction.",
                'severity': 'critical' if decision == 'HOLD' else 'high',
                'timestamp': safe.get('timestamp'),
                'source': 'PRECOMPUTED_DEMO',
            })
        return items

    def list_accounts(self, search=None, limit=100, offset=0):
        df = self.accounts.copy()
        if search:
            query = str(search).strip().lower()
            if query:
                mask = df.account_id.astype(str).str.lower().str.contains(query, regex=False)
                df = df[mask]
        bounded_limit = max(1, min(int(limit), 500))
        bounded_offset = max(0, int(offset))
        page = df.iloc[bounded_offset:bounded_offset + bounded_limit]
        return {
            "count": len(page),
            "total": len(df),
            "offset": bounded_offset,
            "limit": bounded_limit,
            "items": [self._safe_record(row) for row in page.to_dict(orient='records')],
        }

    def get_account_history(self, account_id, limit=100):
        df = self.transactions.copy()
        if account_id:
            df = df[
                (df.sender_account_id.astype(str) == str(account_id))
                | (df.receiver_account_id.astype(str) == str(account_id))
            ]
        bounded_limit = max(1, min(int(limit), 500))
        df = df.sort_values('timestamp', ascending=False) if 'timestamp' in df else df
        return [self._safe_record(row) for row in df.head(bounded_limit).to_dict(orient='records')]
