"""Fixed training protocol. Every value is set BEFORE any validation/test result is seen."""

SEED = 2026
TRAIN_ORIGIN_STRIDE = 4      # every 4th eligible training origin (deterministic)
BATCH_SIZE = 256
EVAL_BATCH_SIZE = 1024
MAX_EPOCHS = 100
PATIENCE = 8                 # epochs without val-loss improvement before stopping
WALL_CAP_SECONDS = 900       # hard cap on fit() per model (15 minutes)
HUBER_DELTA = 1.0            # in scaled space
WEIGHT_DECAY = 1e-2
GRAD_CLIP = 1.0
WARMUP_STEPS = 100
PLATEAU_FACTOR = 0.5
PLATEAU_PATIENCE = 3
MIN_LR = 1e-5
CONTEXT, HORIZON, N_FEATURES, N_CHANNELS = 672, 96, 11, 4

MODELS = {
    "GRU": dict(family="recurrent", lr=1e-3, hidden=128, layers=2, dropout=0.1),
    "TCN": dict(family="convolutional", lr=1e-3, channels=64, kernel=3, blocks=8, dropout=0.1),
    "Transformer": dict(family="attention", lr=5e-4, patch=16, d_model=64, layers=2, heads=4,
                        feedforward=256, dropout=0.1),
}

# --- v2 recipe (follow-up run): all constants fixed before any v2 result ----------------
SEEDS = (2026, 2027, 2028)
GPU_BUDGET_SECONDS = 3600            # total fit time across all v2/_peak runs
V2 = dict(schedule="cosine", stride=1, max_epochs=80, patience=8, wall_cap_seconds=480, warmup_steps=300)
PEAK_QUANTILE = 0.9                  # top decile of TRAIN P_avg and S_avg targets (scaled space)
PEAK_WEIGHT = 3.0                    # extra weight: element weight = 1 + 3 on those targets
COSINE_SAFETY = 0.95                 # fraction of the remaining time the cosine schedule plans to use
