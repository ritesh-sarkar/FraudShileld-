"""GraphSAGE embedding + Edge MLP transaction relationship scorer."""
from pathlib import Path
import numpy as np, pandas as pd, torch
from backend.app.inference.artifact_validation import require_allowlisted_artifact
from backend.app.models.edge_mlp import EdgeMLP

class GraphSAGEEdgeModel:
    def __init__(self, artifact_dir: Path):
        ckpt_path = require_allowlisted_artifact(artifact_dir, 'graphsage_edge_mlp_v5.pt')
        ckpt=torch.load(ckpt_path,map_location='cpu',weights_only=True)
        self.embedding_dim=int(ckpt['embedding_dim'])
        self.model=EdgeMLP(int(ckpt['input_dim']))
        self.model.load_state_dict(ckpt['state_dict']); self.model.eval()

    @torch.no_grad()
    def predict_risk(self, transactions: pd.DataFrame, account_ids: list[str], embeddings: np.ndarray,
                     reference_timestamp=None):
        lookup={str(a):i for i,a in enumerate(account_ids)}
        src=transactions.sender_account_id.astype(str).map(lookup)
        dst=transactions.receiver_account_id.astype(str).map(lookup)
        valid=src.notna() & dst.notna()
        src_i=src.fillna(0).to_numpy(dtype=np.int64); dst_i=dst.fillna(0).to_numpy(dtype=np.int64)
        z_src=embeddings[src_i]; z_dst=embeddings[dst_i]
        ts=pd.to_datetime(transactions.timestamp,utc=True)
        hours=ts.dt.hour.to_numpy(dtype=np.float32); weekdays=ts.dt.dayofweek.to_numpy(dtype=np.float32)
        if reference_timestamp is None:
            reference = ts.min()
        else:
            reference = pd.Timestamp(reference_timestamp)
            if reference.tzinfo is None:
                raise ValueError('reference_timestamp must include a timezone')
            reference = reference.tz_convert('UTC')
        days=((ts-reference).dt.total_seconds()/86400).to_numpy(dtype=np.float32); max_days=max(float(np.nanmax(np.abs(days))),1.0)
        amount=np.log1p(pd.to_numeric(transactions.amount,errors='coerce').fillna(0).clip(lower=0).to_numpy(dtype=np.float32))
        x=np.concatenate([z_src,z_dst,np.abs(z_src-z_dst),z_src*z_dst,amount[:,None],
            np.sin(2*np.pi*hours/24)[:,None],np.cos(2*np.pi*hours/24)[:,None],
            np.sin(2*np.pi*weekdays/7)[:,None],np.cos(2*np.pi*weekdays/7)[:,None],(days/max_days)[:,None]],axis=1).astype(np.float32)
        scores=torch.sigmoid(self.model(torch.tensor(x,dtype=torch.float32))).numpy()
        scores[~valid.to_numpy()]=0.0
        return scores
