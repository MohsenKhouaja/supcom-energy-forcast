"""Three encoders with one shared joint linear head: features -> 96x4.

Input  x [B,672,11] (scaled electrical + 7 calendar channels).
Output y [B,96,4]   (scaled dEa, dEr, P_avg, S_avg). Pmax/Smax are NOT outputs;
they are derived as the horizon max of P_avg / S_avg, as for every other model.
The head always runs in float32, outside autocast, so mixed precision never
quantizes the final prediction.
"""

import torch
from torch import nn
import torch.nn.functional as F

from .config import CONTEXT, HORIZON, MODELS, N_CHANNELS, N_FEATURES


class ForecastNet(nn.Module):
    feature_size = None

    def encode(self, x):
        raise NotImplementedError

    def forward(self, x):
        features = self.encode(x)
        with torch.autocast(device_type=features.device.type, enabled=False):
            return self.head(features.float()).view(-1, HORIZON, N_CHANNELS)


class GRUNet(ForecastNet):
    """Recurrent family: 2-layer GRU, final hidden state of the top layer."""

    def __init__(self, hidden=128, layers=2, dropout=0.1, **_):
        super().__init__()
        self.rnn = nn.GRU(N_FEATURES, hidden, layers, batch_first=True,
                          dropout=dropout if layers > 1 else 0.0)
        self.head = nn.Linear(hidden, HORIZON*N_CHANNELS)

    def encode(self, x):
        output, _ = self.rnn(x)
        return output[:, -1]


class CausalConv1d(nn.Module):
    """Left-padded dilated convolution: output[t] reads only input[<=t]."""

    def __init__(self, n_in, n_out, kernel, dilation):
        super().__init__()
        self.pad = (kernel-1)*dilation
        self.conv = nn.Conv1d(n_in, n_out, kernel, dilation=dilation)

    def forward(self, x):
        return self.conv(F.pad(x, (self.pad, 0)))


class TemporalBlock(nn.Module):
    def __init__(self, n_in, n_out, kernel, dilation, dropout):
        super().__init__()
        self.first = CausalConv1d(n_in, n_out, kernel, dilation)
        self.second = CausalConv1d(n_out, n_out, kernel, dilation)
        self.drop = nn.Dropout(dropout)
        self.skip = nn.Conv1d(n_in, n_out, 1) if n_in != n_out else nn.Identity()

    def forward(self, x):
        y = self.drop(F.relu(self.first(x)))
        y = self.drop(F.relu(self.second(y)))
        return F.relu(y+self.skip(x))


def receptive_field(kernel, blocks):
    """Two convolutions per block, dilation 2**i."""
    return 1+2*(kernel-1)*sum(2**i for i in range(blocks))


class TCNNet(ForecastNet):
    """Convolutional family: dilated causal residual blocks, last-step features."""

    def __init__(self, channels=64, kernel=3, blocks=8, dropout=0.1, **_):
        super().__init__()
        if receptive_field(kernel, blocks) < CONTEXT:
            raise ValueError("Receptive field must cover the whole 672-step context")
        sizes = [N_FEATURES]+[channels]*blocks
        self.blocks = nn.ModuleList(TemporalBlock(sizes[i], sizes[i+1], kernel, 2**i, dropout)
                                    for i in range(blocks))
        self.head = nn.Linear(channels, HORIZON*N_CHANNELS)

    def encode(self, x):
        x = x.transpose(1, 2)
        for block in self.blocks:
            x = block(x)
        return x[:, :, -1]

    def temporal(self, x):
        """Full [B,C,T] activations (used by the causality test)."""
        x = x.transpose(1, 2)
        for block in self.blocks:
            x = block(x)
        return x


class PatchTransformerNet(ForecastNet):
    """Attention family: non-overlapping 16-step patches, learned positions."""

    def __init__(self, patch=16, d_model=64, layers=2, heads=4, feedforward=256, dropout=0.1, **_):
        super().__init__()
        if CONTEXT % patch:
            raise ValueError("Patch length must divide the 672-step context")
        self.patch, self.n_patches = patch, CONTEXT//patch
        self.embed = nn.Linear(patch*N_FEATURES, d_model)
        self.position = nn.Parameter(torch.randn(1, self.n_patches, d_model)*0.02)
        layer = nn.TransformerEncoderLayer(d_model, heads, feedforward, dropout, activation="gelu",
                                           batch_first=True, norm_first=True)
        self.encoder = nn.TransformerEncoder(layer, layers, enable_nested_tensor=False)
        self.norm = nn.LayerNorm(d_model)
        self.head = nn.Linear(2*d_model, HORIZON*N_CHANNELS)

    def patches(self, x):
        return x.reshape(x.shape[0], self.n_patches, self.patch*N_FEATURES)

    def encode(self, x):
        tokens = self.encoder(self.embed(self.patches(x))+self.position)
        tokens = self.norm(tokens)
        return torch.cat([tokens[:, -1], tokens.mean(dim=1)], dim=1)


NETWORKS = {"GRU": GRUNet, "TCN": TCNNet, "Transformer": PatchTransformerNet}


def build_network(name):
    settings = {key: value for key, value in MODELS[name].items() if key not in ("family", "lr")}
    return NETWORKS[name](**settings)
