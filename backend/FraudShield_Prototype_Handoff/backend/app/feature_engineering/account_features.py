"""Historical account behaviour features for Extra Trees and GraphSAGE Node."""
import numpy as np
import pandas as pd

CONTEXT_CUTOFF = pd.Timestamp('2017-06-07T00:00:00Z')

def build_account_context_features(account_frame: pd.DataFrame, tx_frame: pd.DataFrame,
                                   cutoff: pd.Timestamp = CONTEXT_CUTOFF) -> pd.DataFrame:
    base=account_frame[['account_id','initial_deposit']].copy().set_index('account_id')
    base['log_initial_deposit']=np.log1p(pd.to_numeric(base.initial_deposit,errors='coerce').clip(lower=0))
    base=base.drop(columns=['initial_deposit'])
    txc=tx_frame.loc[pd.to_datetime(tx_frame.timestamp,utc=True)<=cutoff].copy()
    txc['amount']=pd.to_numeric(txc.amount,errors='coerce').fillna(0).clip(lower=0)
    # outgoing / incoming behavior
    out=txc.groupby('sender_account_id').amount.agg(out_tx_count='count',out_amount_sum='sum',out_amount_mean='mean',out_amount_median='median',out_amount_std='std',out_amount_max='max',out_amount_min='min')
    out.index.name='account_id'
    out_unique=txc.groupby('sender_account_id').receiver_account_id.nunique().rename('out_unique_partners'); out_unique.index.name='account_id'
    op=txc.groupby(['sender_account_id','receiver_account_id']).amount.sum().rename('pair_amount').reset_index()
    op['share']=op.pair_amount/op.groupby('sender_account_id').pair_amount.transform('sum').replace(0,np.nan)
    out_hhi=op.assign(ss=op.share.fillna(0)**2).groupby('sender_account_id').ss.sum().rename('out_partner_amount_hhi'); out_hhi.index.name='account_id'
    inc=txc.groupby('receiver_account_id').amount.agg(in_tx_count='count',in_amount_sum='sum',in_amount_mean='mean',in_amount_median='median',in_amount_std='std',in_amount_max='max',in_amount_min='min')
    inc.index.name='account_id'
    in_unique=txc.groupby('receiver_account_id').sender_account_id.nunique().rename('in_unique_partners'); in_unique.index.name='account_id'
    ip=txc.groupby(['receiver_account_id','sender_account_id']).amount.sum().rename('pair_amount').reset_index()
    ip['share']=ip.pair_amount/ip.groupby('receiver_account_id').pair_amount.transform('sum').replace(0,np.nan)
    in_hhi=ip.assign(ss=ip.share.fillna(0)**2).groupby('receiver_account_id').ss.sum().rename('in_partner_amount_hhi'); in_hhi.index.name='account_id'
    f=base.join(out).join(out_unique).join(out_hhi).join(inc).join(in_unique).join(in_hhi)
    # daily activity and gaps
    evout=txc[['sender_account_id','timestamp']].rename(columns={'sender_account_id':'account_id'})
    evin=txc[['receiver_account_id','timestamp']].rename(columns={'receiver_account_id':'account_id'})
    ev=pd.concat([evout,evin],ignore_index=True); ev['event_day']=pd.to_datetime(ev.timestamp,utc=True).dt.floor('D')
    daily=ev.groupby(['account_id','event_day']).size().rename('daily_tx_count').reset_index()
    ds=daily.groupby('account_id').daily_tx_count.agg(active_days='count',daily_tx_mean='mean',daily_tx_std='std',daily_tx_max='max')
    dg=daily.sort_values(['account_id','event_day']).copy(); dg['gap_days']=dg.groupby('account_id').event_day.diff().dt.total_seconds()/86400
    gaps=dg.groupby('account_id').gap_days.agg(active_day_gap_mean='mean',active_day_gap_median='median',active_day_gap_std='std')
    # counterparties and reciprocals
    outsets=txc.groupby('sender_account_id').receiver_account_id.agg(lambda x:set(x.astype(str)))
    insets=txc.groupby('receiver_account_id').sender_account_id.agg(lambda x:set(x.astype(str)))
    pr=pd.concat([txc[['sender_account_id','receiver_account_id']].rename(columns={'sender_account_id':'account_id','receiver_account_id':'partner_id'}),
                  txc[['receiver_account_id','sender_account_id']].rename(columns={'receiver_account_id':'account_id','sender_account_id':'partner_id'})],ignore_index=True)
    unique=pr.groupby('account_id').partner_id.nunique().rename('unique_partners_total')
    mutual=pd.Series({aid:len(outsets.get(aid,set()).intersection(insets.get(aid,set()))) for aid in base.index},name='mutual_counterparties')
    for part in [ds,gaps,unique,mutual]: f=f.join(part)
    f=f.apply(pd.to_numeric,errors='coerce')
    outc=f.get('out_tx_count',pd.Series(0,index=f.index)).fillna(0); incount=f.get('in_tx_count',pd.Series(0,index=f.index)).fillna(0)
    outs=f.get('out_amount_sum',pd.Series(0,index=f.index)).fillna(0); ins=f.get('in_amount_sum',pd.Series(0,index=f.index)).fillna(0)
    total=outs+ins
    f['total_tx_count']=outc+incount; f['total_amount']=total; f['net_out_amount']=outs-ins
    f['net_out_amount_ratio']=(outs-ins)/(total+1); f['in_out_count_ratio']=incount/(outc+1); f['in_out_amount_ratio']=ins/(outs+1)
    f['mutual_partner_ratio']=f.mutual_counterparties.fillna(0)/(f.unique_partners_total.fillna(0)+1)
    return f.replace([np.inf,-np.inf],np.nan).fillna(0).astype(np.float32)
