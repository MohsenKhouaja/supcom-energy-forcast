"""Load the existing processed artifacts, read-only, and verify them before use.

Nothing here writes to data/. features.npy already holds the electrical channels
scaled by the saved train-only scaler; this is verified by inverting it against
em_virtual.parquet (so no second scaling is applied).
"""

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from smartgrid.data.scaling import ElectricalScaler
from smartgrid.models.base import CHANNELS


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024*1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_context(root):
    directory = Path(root)/"data/processed"
    metadata = json.loads((directory/"features.json").read_text(encoding="utf-8"))
    for name, key in {"em_virtual.parquet": "source_em_sha256", "scaler.json": "scaler_sha256",
                      "features.npy": "features_sha256"}.items():
        if sha256(directory/name) != metadata[key]:
            raise ValueError(f"Processed artifact hash mismatch: {name}")
    scaler_json = json.loads((directory/"scaler.json").read_text(encoding="utf-8"))
    frame = pd.read_parquet(directory/"em_virtual.parquet").set_index("timestamp")
    if not (frame.index[1:]-frame.index[:-1] == pd.Timedelta(minutes=15)).all():
        raise ValueError("Canonical grid must remain explicit and consecutive")
    physical = frame.loc[:, list(CHANNELS)].to_numpy(dtype=np.float64)
    saved = np.load(directory/"features.npy", mmap_mode="r", allow_pickle=False)
    # features.npy already stores the electrical channels scaled with scaler.json (verified below).
    table = np.array(saved, dtype=np.float32)
    scaler = ElectricalScaler.load(directory/"scaler.json")
    both = np.isfinite(physical).all(axis=1)
    difference = np.abs(scaler.inverse_electrical(table[both, :4].astype(np.float64))-physical[both])
    if not np.isfinite(difference).all() or difference.max() > 1e-3:
        raise ValueError("features.npy is not the scaler-transformed em_virtual.parquet")
    origins = {split: pd.read_parquet(directory/file).origin_index.to_numpy(dtype=np.int64)
               for split, file in metadata["origin_files"].items()}
    flags = frame.is_imputed.fillna(True).to_numpy(dtype=bool)
    for split, values in origins.items():
        positions = values[:, None]+np.arange(1, 97)
        period = metadata["split_config"]["splits"][split]
        if flags[positions].any() or not np.isfinite(physical[positions]).all():
            raise ValueError(f"Non-observed target detected in {split}")
        if (frame.index[values+1] < pd.Timestamp(period["start"])).any() or (
                frame.index[values+96] >= pd.Timestamp(period["end"])+pd.Timedelta(days=1)).any():
            raise ValueError(f"Targets cross their {split} boundary")
    return dict(directory=directory, metadata=metadata, scaler=scaler_json, frame=frame,
                physical=physical, table=table, origins=origins)
