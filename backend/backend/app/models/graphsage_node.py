"""GraphSAGE Node scorer: combines historical account features and context graph neighbours."""
from pathlib import Path
import joblib, numpy as np, pandas as pd, torch
from backend.app.inference.artifact_validation import require_allowlisted_artifact
from backend.app.models.mean_graphsage import MeanGraphSAGE
from backend.app.feature_engineering.account_features import build_account_context_features, CONTEXT_CUTOFF

class GraphSAGENodeModel:
    def __init__(self, artifact_dir: Path):
        ckpt_path = require_allowlisted_artifact(artifact_dir, 'graphsage_node_v5.pt')
        prep_path = require_allowlisted_artifact(artifact_dir, 'graphsage_node_preprocessing_v5.joblib')
        ckpt=torch.load(ckpt_path,map_location='cpu',weights_only=True)
        prep=joblib.load(prep_path)
        self.imputer=prep['imputer']; self.scaler=prep['scaler']; self.feature_columns=list(prep['feature_columns']); self.threshold=float(prep['threshold'])
        self.model=MeanGraphSAGE(int(ckpt['input_dim']),int(ckpt['hidden_dim']),int(ckpt['embedding_dim']))
        self.model.load_state_dict(ckpt['state_dict']); self.model.eval()

    @torch.no_grad()
    def score_accounts(self, accounts: pd.DataFrame, transactions: pd.DataFrame, cutoff=CONTEXT_CUTOFF):
        """Returns account risk and embeddings in the input accounts row order."""
        features=build_account_context_features(accounts,transactions,cutoff=cutoff).reindex(accounts.account_id.astype(str))
        x=features.reindex(columns=self.feature_columns)
        x=self.scaler.transform(self.imputer.transform(x)).astype(np.float32)
        ids=accounts.account_id.astype(str).tolist(); idx={a:i for i,a in enumerate(ids)}
        tx=transactions.loc[pd.to_datetime(transactions.timestamp,utc=True)<=cutoff,['sender_account_id','receiver_account_id']]
        src=tx.sender_account_id.astype(str).map(idx); dst=tx.receiver_account_id.astype(str).map(idx)
        keep=src.notna() & dst.notna(); src=src[keep].to_numpy(dtype=np.int64); dst=dst[keep].to_numpy(dtype=np.int64)
        rows=np.concatenate([dst,src]); cols=np.concatenate([src,dst]); deg=np.bincount(rows,minlength=len(ids)).astype(np.float32)
        vals=1.0/np.maximum(deg[rows],1.0)
        adj=torch.sparse_coo_tensor(torch.tensor(np.vstack([rows,cols]),dtype=torch.long),torch.tensor(vals,dtype=torch.float32),(len(ids),len(ids))).coalesce()
        logits,emb=self.model(torch.tensor(x,dtype=torch.float32),adj)
        return pd.DataFrame({'account_id':ids,'graphsage_risk':torch.sigmoid(logits).numpy()},index=None), emb.numpy()
