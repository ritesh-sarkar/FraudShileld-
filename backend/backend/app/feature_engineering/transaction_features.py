"""Causal transaction feature engineering for XGBoost V6.

Purpose: create features from transactions that happened before the current event.
It intentionally excludes SAR labels from the model inputs.
"""
from __future__ import annotations
import numpy as np
import pandas as pd

CONTEXT_CUTOFF = pd.Timestamp('2017-06-07T00:00:00Z')
FEATURE_COLUMNS = [
    'log_amount','hour','day_of_week','days_from_start',
    'sender_initial_deposit','receiver_initial_deposit',
    'sender_prior_count_log','sender_prior_sum_log','sender_prior_avg_log','sender_prior_active_days',
    'receiver_prior_count_log','receiver_prior_sum_log','receiver_prior_avg_log','receiver_prior_active_days',
    'pair_prior_count_log','pair_prior_sum_log','pair_prior_avg_log',
    'amount_vs_sender_avg','amount_vs_receiver_avg','amount_vs_pair_avg',
    'amount_to_sender_deposit','amount_to_receiver_deposit'
]

def _add_prior_features(frame: pd.DataFrame, id_col: str, prefix: str) -> pd.DataFrame:
    agg=(frame.groupby([id_col,'timestamp'],sort=False,observed=True)
         .agg(n_at_time=('amount','size'),sum_at_time=('amount','sum')).reset_index()
         .sort_values([id_col,'timestamp'],kind='mergesort'))
    g=agg.groupby(id_col,sort=False,observed=True)
    agg[f'{prefix}_prior_count']=g['n_at_time'].cumsum()-agg['n_at_time']
    agg[f'{prefix}_prior_sum']=g['sum_at_time'].cumsum()-agg['sum_at_time']
    out=frame.merge(agg[[id_col,'timestamp',f'{prefix}_prior_count',f'{prefix}_prior_sum']],
                    on=[id_col,'timestamp'],how='left',sort=False,validate='many_to_one')
    out[f'{prefix}_prior_avg']=out[f'{prefix}_prior_sum']/out[f'{prefix}_prior_count'].replace(0,np.nan)
    return out

def build_transaction_features(transactions: pd.DataFrame, accounts: pd.DataFrame,
                                cutoff: pd.Timestamp = CONTEXT_CUTOFF) -> pd.DataFrame:
    """Return post-cutoff prediction rows with the exact V6 XGBoost feature columns."""
    deposit_map=accounts.set_index('account_id')['initial_deposit'].to_dict()
    parts=[]
    for seed, chunk in transactions.groupby('simulation_seed',sort=True):
        d=chunk[['transaction_id','sender_account_id','receiver_account_id','amount','timestamp','simulation_seed','split_role']].copy()
        d['timestamp']=pd.to_datetime(d['timestamp'],utc=True,errors='coerce')
        d['amount']=pd.to_numeric(d['amount'],errors='coerce').fillna(0).clip(lower=0).astype('float32')
        d=d.sort_values(['timestamp','transaction_id'],kind='mergesort').reset_index(drop=True)
        d=_add_prior_features(d,'sender_account_id','sender')
        d=_add_prior_features(d,'receiver_account_id','receiver')
        pair=(d.groupby(['sender_account_id','receiver_account_id','timestamp'],sort=False,observed=True)
              .agg(pair_n_at_time=('amount','size'),pair_sum_at_time=('amount','sum')).reset_index()
              .sort_values(['sender_account_id','receiver_account_id','timestamp'],kind='mergesort'))
        pg=pair.groupby(['sender_account_id','receiver_account_id'],sort=False,observed=True)
        pair['pair_prior_count']=pg['pair_n_at_time'].cumsum()-pair['pair_n_at_time']
        pair['pair_prior_sum']=pg['pair_sum_at_time'].cumsum()-pair['pair_sum_at_time']
        d=d.merge(pair[['sender_account_id','receiver_account_id','timestamp','pair_prior_count','pair_prior_sum']],
                  on=['sender_account_id','receiver_account_id','timestamp'],how='left',sort=False,validate='many_to_one')
        d['pair_prior_avg']=d['pair_prior_sum']/d['pair_prior_count'].replace(0,np.nan)
        for id_col,prefix in [('sender_account_id','sender'),('receiver_account_id','receiver')]:
            active=d[[id_col,'timestamp']].copy(); active['event_day']=active['timestamp'].dt.floor('D')
            active=active[[id_col,'event_day']].drop_duplicates().sort_values([id_col,'event_day'],kind='mergesort')
            active[f'{prefix}_prior_active_days']=active.groupby(id_col,sort=False).cumcount()
            d['event_day']=d['timestamp'].dt.floor('D')
            d=d.merge(active,on=[id_col,'event_day'],how='left',sort=False,validate='many_to_one')
            d=d.drop(columns=['event_day'])
        d['sender_initial_deposit']=d.sender_account_id.map(deposit_map).fillna(0).astype('float32')
        d['receiver_initial_deposit']=d.receiver_account_id.map(deposit_map).fillna(0).astype('float32')
        d['hour']=d.timestamp.dt.hour.astype('int8')
        d['day_of_week']=d.timestamp.dt.dayofweek.astype('int8')
        d['days_from_start']=((d.timestamp-d.timestamp.min()).dt.total_seconds()/86400).astype('float32')
        d['log_amount']=np.log1p(d.amount)
        for prefix in ['sender','receiver']:
            d[f'{prefix}_prior_count_log']=np.log1p(d[f'{prefix}_prior_count'].fillna(0))
            d[f'{prefix}_prior_sum_log']=np.log1p(d[f'{prefix}_prior_sum'].fillna(0).clip(lower=0))
            d[f'{prefix}_prior_avg_log']=np.log1p(d[f'{prefix}_prior_avg'].fillna(0).clip(lower=0))
        d['pair_prior_count_log']=np.log1p(d.pair_prior_count.fillna(0))
        d['pair_prior_sum_log']=np.log1p(d.pair_prior_sum.fillna(0).clip(lower=0))
        d['pair_prior_avg_log']=np.log1p(d.pair_prior_avg.fillna(0).clip(lower=0))
        d['amount_vs_sender_avg']=d.amount/(d.sender_prior_avg.fillna(0)+1.0)
        d['amount_vs_receiver_avg']=d.amount/(d.receiver_prior_avg.fillna(0)+1.0)
        d['amount_vs_pair_avg']=d.amount/(d.pair_prior_avg.fillna(0)+1.0)
        d['amount_to_sender_deposit']=d.amount/(d.sender_initial_deposit+1.0)
        d['amount_to_receiver_deposit']=d.amount/(d.receiver_initial_deposit+1.0)
        d=d.loc[d.timestamp>cutoff].copy()
        parts.append(d[['transaction_id','simulation_seed','split_role','timestamp','sender_account_id','receiver_account_id','amount']+FEATURE_COLUMNS])
    return pd.concat(parts,ignore_index=True)
