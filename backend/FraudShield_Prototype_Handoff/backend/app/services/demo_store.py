"""Reads precomputed test-seed demo fixtures. No live bank connection."""
from pathlib import Path
import json
import pandas as pd

class DemoStore:
    def __init__(self, root: Path):
        self.demo_dir = root / 'demo_data'
        self.transactions = pd.read_csv(self.demo_dir / 'demo_transactions_all_test.csv')
        self.accounts = pd.read_csv(self.demo_dir / 'demo_account_risks.csv')
        self.overview = json.loads((self.demo_dir / 'dashboard_overview.json').read_text())

    def get_transactions(self, decision=None, search=None, limit=100):
        df = self.transactions.copy()
        if decision:
            df = df[df.prototype_decision.str.upper() == decision.upper()]
        if search:
            q = str(search).lower()
            mask = df.transaction_id.astype(str).str.lower().str.contains(q, regex=False)
            mask |= df.sender_account_id.astype(str).str.lower().str.contains(q, regex=False)
            mask |= df.receiver_account_id.astype(str).str.lower().str.contains(q, regex=False)
            df = df[mask]
        return df.head(max(1, min(int(limit), 500))).to_dict(orient='records')

    def get_transaction(self, transaction_id):
        hit = self.transactions[self.transactions.transaction_id.astype(str) == str(transaction_id)]
        return None if hit.empty else hit.iloc[0].to_dict()

    def get_account(self, account_id):
        hit = self.accounts[self.accounts.account_id.astype(str) == str(account_id)]
        return None if hit.empty else hit.iloc[0].to_dict()
