"""Maps causal transaction features into the Isolation Forest feature schema."""
import numpy as np
import pandas as pd

ANOMALY_FEATURE_COLUMNS=[
 'log_amount','s_prior_count_log','r_prior_count_log','p_prior_count_log',
 'amount_vs_s_prior_avg','amount_vs_r_prior_avg','amount_vs_p_prior_avg',
 'amount_to_sender_deposit','amount_to_receiver_deposit',
 'hour_sin','hour_cos','dow_sin','dow_cos'
]

def build_anomaly_features(transaction_features: pd.DataFrame) -> pd.DataFrame:
    ts=pd.to_datetime(transaction_features.timestamp,utc=True)
    hour=ts.dt.hour.to_numpy(dtype=np.float32)
    dow=ts.dt.dayofweek.to_numpy(dtype=np.float32)
    out=pd.DataFrame(index=transaction_features.index)
    out['log_amount']=transaction_features['log_amount']
    out['s_prior_count_log']=transaction_features['sender_prior_count_log']
    out['r_prior_count_log']=transaction_features['receiver_prior_count_log']
    out['p_prior_count_log']=transaction_features['pair_prior_count_log']
    out['amount_vs_s_prior_avg']=transaction_features['amount_vs_sender_avg']
    out['amount_vs_r_prior_avg']=transaction_features['amount_vs_receiver_avg']
    out['amount_vs_p_prior_avg']=transaction_features['amount_vs_pair_avg']
    out['amount_to_sender_deposit']=transaction_features['amount_to_sender_deposit']
    out['amount_to_receiver_deposit']=transaction_features['amount_to_receiver_deposit']
    out['hour_sin']=np.sin(2*np.pi*hour/24)
    out['hour_cos']=np.cos(2*np.pi*hour/24)
    out['dow_sin']=np.sin(2*np.pi*dow/7)
    out['dow_cos']=np.cos(2*np.pi*dow/7)
    return out.reindex(columns=ANOMALY_FEATURE_COLUMNS).replace([np.inf,-np.inf],np.nan).fillna(0).astype(np.float32)
