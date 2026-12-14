"""Mean GraphSAGE architecture used by the FraudShield V5 baseline."""
import torch
from torch import nn
import torch.nn.functional as F

class MeanGraphSAGE(nn.Module):
    """Two-layer mean-neighbour GraphSAGE with an account classifier head."""
    def __init__(self, input_dim: int, hidden_dim: int = 64, embedding_dim: int = 32, dropout: float = 0.25):
        super().__init__()
        self.self1 = nn.Linear(input_dim, hidden_dim)
        self.neigh1 = nn.Linear(input_dim, hidden_dim, bias=False)
        self.self2 = nn.Linear(hidden_dim, embedding_dim)
        self.neigh2 = nn.Linear(hidden_dim, embedding_dim, bias=False)
        self.dropout = float(dropout)
        self.classifier = nn.Linear(embedding_dim, 1)

    def forward(self, x, adjacency):
        neigh1 = torch.sparse.mm(adjacency, x)
        h = F.relu(self.self1(x) + self.neigh1(neigh1))
        h = F.dropout(h, p=self.dropout, training=self.training)
        neigh2 = torch.sparse.mm(adjacency, h)
        z = F.relu(self.self2(h) + self.neigh2(neigh2))
        z = F.dropout(z, p=self.dropout, training=self.training)
        return self.classifier(z).squeeze(-1), z
