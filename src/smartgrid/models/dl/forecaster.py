"""Shared training/inference wrapper implementing the ForecastModel contract.

Windows stay lazy: ONE scaled float32 [N,11] table lives on the device and each
batch is gathered by origin index (X = table[t-671:t+1], y = table[t+1:t+97,:4]),
never stacked in advance. Training protocol (all constants in config.py): Huber
loss in scaled space, AdamW, fp16 mixed precision with a float32 head, batch 256,
every 4th training origin, early stopping on validation loss, restore the best
validation checkpoint, hard wall-clock cap on fit(), fixed seed.
"""

import math
import random
import time

import numpy as np
import torch
import torch.nn.functional as F

from smartgrid.models.base import ForecastModel
from . import config
from .networks import build_network


class EarlyStopper:
    """Track the best loss; stop after `patience` consecutive non-improvements."""

    def __init__(self, patience):
        self.patience, self.best, self.best_epoch, self.bad = patience, np.inf, None, 0

    def update(self, loss, epoch):
        if loss < self.best:
            self.best, self.best_epoch, self.bad = float(loss), epoch, 0
            return True
        self.bad += 1
        return False

    @property
    def should_stop(self):
        return self.bad >= self.patience


class WindowGather:
    """Index-based gather from the single shared table (no window stacking)."""

    def __init__(self, table, device):
        table = np.asarray(table)
        if table.dtype != np.float32 or table.ndim != 2 or table.shape[1] != config.N_FEATURES:
            raise ValueError("Expected one scaled float32 [N,11] table")
        self.device = torch.device(device)
        self.table = torch.from_numpy(np.ascontiguousarray(table)).to(self.device)
        self.past = torch.arange(-config.CONTEXT+1, 1, device=self.device)
        self.future = torch.arange(1, config.HORIZON+1, device=self.device)

    def check(self, origins):
        origins = np.asarray(origins)
        if origins.ndim != 1 or not np.issubdtype(origins.dtype, np.integer):
            raise ValueError("Origins must be a one-dimensional integer array")
        if len(origins) and (origins.min() < config.CONTEXT-1
                             or origins.max()+config.HORIZON >= len(self.table)):
            raise ValueError("Origin lacks full context or horizon")
        return torch.from_numpy(origins.astype(np.int64)).to(self.device)

    def inputs(self, origins):
        return self.table[origins[:, None]+self.past]

    def targets(self, origins):
        return self.table[origins[:, None]+self.future][:, :, :config.N_CHANNELS]

    def all_finite(self, origins):
        """True only if every input AND target value of every window is finite."""
        for start in range(0, len(origins), config.EVAL_BATCH_SIZE):
            chunk = origins[start:start+config.EVAL_BATCH_SIZE]
            if not (torch.isfinite(self.inputs(chunk)).all() and torch.isfinite(self.targets(chunk)).all()):
                return False
        return True


def cosine_lr(base_lr, min_lr, progress):
    """Cosine decay from base_lr to min_lr as progress goes 0 -> 1 (clamped)."""
    progress = min(max(progress, 0.0), 1.0)
    return min_lr+0.5*(base_lr-min_lr)*(1+math.cos(math.pi*progress))


def peak_weights(target, threshold, extra_weight):
    """Element weights [B,96,4]: 1 everywhere, 1+extra on P_avg/S_avg targets >= their train p90.

    threshold is a length-2 tensor (P_avg, S_avg) in scaled space; dEa/dEr never get extra weight.
    """
    weights = torch.ones_like(target)
    weights[:, :, 2:4] += extra_weight*(target[:, :, 2:4] >= threshold).to(target.dtype)
    return weights


def seed_everything(seed):
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)
    torch.backends.cudnn.benchmark = False
    torch.backends.cudnn.deterministic = True


class TorchForecaster(ForecastModel):
    def __init__(self, model_name, table, *, device="cuda", wall_cap_seconds=None, stride=None,
                 max_epochs=None, patience=None, progress=None, seed=None, schedule="plateau",
                 warmup_steps=None, peak_weight=0.0, peak_quantile=None):
        self.model_name = model_name
        self.settings = config.MODELS[model_name]
        self.device = torch.device(device)
        self.amp = self.device.type == "cuda"
        self.wall_cap = config.WALL_CAP_SECONDS if wall_cap_seconds is None else wall_cap_seconds
        self.stride = config.TRAIN_ORIGIN_STRIDE if stride is None else stride
        self.max_epochs = config.MAX_EPOCHS if max_epochs is None else max_epochs
        self.patience = config.PATIENCE if patience is None else patience
        self.progress = progress
        self.seed = config.SEED if seed is None else int(seed)
        if schedule not in ("plateau", "cosine"):
            raise ValueError("schedule must be 'plateau' or 'cosine'")
        self.schedule = schedule
        self.warmup_steps = config.WARMUP_STEPS if warmup_steps is None else int(warmup_steps)
        self.peak_weight = float(peak_weight)
        self.peak_quantile = config.PEAK_QUANTILE if peak_quantile is None else peak_quantile
        self.peak_threshold, self.schedule_epochs = None, None
        seed_everything(self.seed)
        self.net = build_network(model_name).to(self.device)
        self.gather = WindowGather(table, self.device)
        self.history, self.stop_reason, self.best_epoch = [], None, None
        self.best_val_loss, self.peak_gpu_mb, self.train_origins_used = np.nan, np.nan, 0

    @property
    def name(self):
        return self.model_name

    @property
    def n_parameters(self):
        return int(sum(p.numel() for p in self.net.parameters() if p.requires_grad))

    def _forward(self, x):
        with torch.autocast(device_type=self.device.type, dtype=torch.float16, enabled=self.amp):
            return self.net(x)

    def _sync(self):
        if self.device.type == "cuda":
            torch.cuda.synchronize()

    def _weights(self, target):
        return peak_weights(target, self.peak_threshold, self.peak_weight) if self.peak_weight else None

    def _loss(self, prediction, target, reduction="mean"):
        element = F.huber_loss(prediction, target, delta=config.HUBER_DELTA, reduction="none")
        weights = self._weights(target)
        if weights is not None:
            element = element*weights
        return element.mean() if reduction == "mean" else element.sum()

    def _fit_peak_threshold(self, origins):
        """Train-only p90 of the scaled P_avg and S_avg targets (all horizons of the used origins)."""
        values = [self.gather.targets(origins[i:i+config.EVAL_BATCH_SIZE])[:, :, 2:4].reshape(-1, 2).cpu().numpy()
                  for i in range(0, len(origins), config.EVAL_BATCH_SIZE)]
        quantile = np.quantile(np.concatenate(values), self.peak_quantile, axis=0)
        self.peak_threshold = torch.tensor(quantile, dtype=torch.float32, device=self.device)

    def _validate(self, origins, deadline):
        """Objective loss and mean absolute error in scaled space; None if the cap hit.

        Objective = Huber, with the peak weights when the peak variant is trained.
        """
        self.net.eval()
        huber = absolute = plain = 0.0
        with torch.no_grad():
            for start in range(0, len(origins), config.EVAL_BATCH_SIZE):
                if time.perf_counter() > deadline:
                    return None
                chunk = origins[start:start+config.EVAL_BATCH_SIZE]
                prediction = self._forward(self.gather.inputs(chunk)).float()
                target = self.gather.targets(chunk)
                huber += self._loss(prediction, target, "sum").item()
                plain += F.huber_loss(prediction, target, delta=config.HUBER_DELTA, reduction="sum").item()
                absolute += (prediction-target).abs().sum().item()
        count = len(origins)*config.HORIZON*config.N_CHANNELS
        return huber/count, absolute/count, plain/count

    def fit(self, train_origins, val_origins):
        started = time.perf_counter()
        deadline = started+self.wall_cap
        train = self.gather.check(np.asarray(train_origins)[::self.stride])
        val = self.gather.check(val_origins)
        if not (self.gather.all_finite(train) and self.gather.all_finite(val)):
            raise ValueError("Training/validation windows must have finite inputs and targets")
        self.train_origins_used = len(train)
        if self.peak_weight:
            self._fit_peak_threshold(train)
        if self.device.type == "cuda":
            torch.cuda.reset_peak_memory_stats()
        optimizer = torch.optim.AdamW(self.net.parameters(), lr=self.settings["lr"],
                                      weight_decay=config.WEIGHT_DECAY)
        grad_scaler = torch.amp.GradScaler("cuda", enabled=self.amp)
        stopper = EarlyStopper(self.patience)
        base_lr, plateau, step, best_state = self.settings["lr"], 0, 0, None
        total_epochs, epoch_started = self.max_epochs, None
        self.stop_reason = "max_epochs"
        for epoch in range(1, self.max_epochs+1):
            self.net.train()
            epoch_started = time.perf_counter()
            order = torch.randperm(len(train), generator=torch.Generator().manual_seed(self.seed+epoch))
            order = order.to(self.device)
            total = torch.zeros((), device=self.device)
            seen, capped = 0, False
            for start in range(0, len(order), config.BATCH_SIZE):
                if step % 10 == 0:
                    self._sync()
                if time.perf_counter() > deadline:
                    capped = True
                    break
                batch = train[order[start:start+config.BATCH_SIZE]]
                if self.schedule == "cosine":
                    progress = (epoch-1+start/len(order))/total_epochs
                    lr = cosine_lr(base_lr, config.MIN_LR, progress)*min(1.0, (step+1)/self.warmup_steps)
                else:
                    lr = base_lr*min(1.0, (step+1)/self.warmup_steps)
                for group in optimizer.param_groups:
                    group["lr"] = lr
                prediction = self._forward(self.gather.inputs(batch))
                loss = self._loss(prediction.float(), self.gather.targets(batch))
                optimizer.zero_grad(set_to_none=True)
                grad_scaler.scale(loss).backward()
                grad_scaler.unscale_(optimizer)
                torch.nn.utils.clip_grad_norm_(self.net.parameters(), config.GRAD_CLIP)
                grad_scaler.step(optimizer)
                grad_scaler.update()
                total += loss.detach()*len(batch)
                seen += len(batch)
                step += 1
            if capped:
                self.stop_reason = "time_cap"
                break
            validation = self._validate(val, deadline)
            if validation is None:
                self.stop_reason = "time_cap"
                break
            val_loss, val_mae, val_plain = validation
            improved = stopper.update(val_loss, epoch)
            if improved:
                best_state = {key: value.detach().clone() for key, value in self.net.state_dict().items()}
                plateau = 0
            elif self.schedule == "plateau":
                plateau += 1
                if plateau >= config.PLATEAU_PATIENCE:
                    base_lr, plateau = max(config.MIN_LR, base_lr*config.PLATEAU_FACTOR), 0
            if self.schedule == "cosine" and epoch == 2:
                # Plan the cosine over the epochs that fit the remaining wall cap (epoch 2 excludes CUDA warm-up).
                per_epoch = time.perf_counter()-epoch_started
                affordable = int((deadline-time.perf_counter())*config.COSINE_SAFETY/max(per_epoch, 1e-6))
                total_epochs = max(3, min(self.max_epochs, 2+affordable))
                self.schedule_epochs = total_epochs
            row = dict(epoch=epoch, train_loss=float(total.item()/max(seen, 1)), val_loss=val_loss,
                       val_mae_scaled=val_mae, val_plain_huber=val_plain, lr=lr, elapsed_seconds=time.perf_counter()-started,
                       improved=bool(improved))
            self.history.append(row)
            if self.progress:
                self.progress(dict(model=self.name, **row))
            if stopper.should_stop:
                self.stop_reason = "early_stopping"
                break
            if self.schedule == "cosine" and epoch >= total_epochs:
                self.stop_reason = "schedule_complete"
                break
        self._sync()
        if best_state is not None:
            self.net.load_state_dict(best_state)
        elif self.stop_reason == "time_cap":
            self.stop_reason = "time_cap_before_first_validation"
        self.best_epoch, self.best_val_loss = stopper.best_epoch, stopper.best
        if self.schedule == "cosine" and self.schedule_epochs is None:
            self.schedule_epochs = total_epochs
        if self.device.type == "cuda":
            self.peak_gpu_mb = torch.cuda.max_memory_allocated()/1e6
        self.net.eval()

    def predict(self, origins):
        """Scaled [n,96,4] float64; NaN for any window with a non-finite input."""
        origins = self.gather.check(origins)
        self.net.eval()
        output = np.full((len(origins), config.HORIZON, config.N_CHANNELS), np.nan)
        with torch.no_grad():
            for start in range(0, len(origins), config.EVAL_BATCH_SIZE):
                chunk = origins[start:start+config.EVAL_BATCH_SIZE]
                x = self.gather.inputs(chunk)
                prediction = self._forward(x).float()
                prediction[~torch.isfinite(x).all(dim=(1, 2))] = float("nan")
                output[start:start+len(chunk)] = prediction.cpu().numpy()
        return output
