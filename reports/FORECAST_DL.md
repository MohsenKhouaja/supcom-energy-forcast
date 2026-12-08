# Deep-learning benchmark: GRU, TCN, Transformer

Run `20261208T130435Z_18a534db` (rows appended to `reports/benchmark.csv`, 35-column schema, unchanged). Data, splits, scaler and metrics are the existing ones: windows X[672,11] -> y[96,4] gathered lazily by origin index, the saved train-only `scaler.json`, and the same harness that scored the baselines, Random Forest and XGBoost. All metrics below are physical-unit metrics. Validation is the selection split; **test is descriptive only** and was scored once, after training had stopped.

## Models

One model per family, each with a single joint linear head mapping the encoder features to 96x4 (dEa, dEr, P_avg, S_avg). Pmax and Smax are not outputs: they are the maximum over the 96-step horizon of P_avg and S_avg, exactly as for every other model.

| Model | Family | Encoder | Head |
|---|---|---|---|
| GRU | recurrent | 2-layer GRU, hidden 128, dropout 0.1; final top-layer hidden state (128) | Linear 128 -> 384 |
| TCN | convolutional | 8 residual blocks x 2 dilated causal convs (kernel 3, dilations 1..128, 64 channels, receptive field 1,021 >= 672); last time step (64) | Linear 64 -> 384 |
| Transformer | attention | 42 patches of 16 steps (16x11 -> d_model 64), learned positions, 2 pre-norm encoder layers, 4 heads, FF 256; last token + mean token (128) | Linear 128 -> 384 |

## Training protocol (fixed before any result was seen)

Huber loss (delta 1.0) in scaled space; AdamW (weight decay 0.01), lr 1e-3 (Transformer 5e-4), 100-step warm-up, lr x0.5 after 3 epochs without improvement; gradient clip 1.0; fp16 autocast with a float32 head and GradScaler; batch 256; every 4th eligible train origin (18,410 of 73,640 eligible); early stopping on validation Huber loss over ALL validation origins (patience 8, max 100 epochs), best-validation weights restored; hard cap 15 min per model on `fit`; seed 2026; one NVIDIA A40. Dropout is active in training only.

## Results: validation, paired origins

WAPE (%) of each model on the validation origins where the Daily seasonal-naive forecast and the model's own forecast are both finite (24,168 of 25,124 origins; the other origins lack an observed lag-96 history). Lower is better; best per channel in bold. Everything is recomputed from the saved prediction Parquets with the existing `evaluate`, so tree and deep models are scored on identical windows.

| Model | Paired windows | dEa | dEr | P_avg | S_avg |
|---|---|---|---|---|---|
| Persistence | 24168 | 23.927 | 32.602 | 23.898 | 22.512 |
| SeasonalNaiveDaily | 24168 | 18.195 | **29.344** | 18.162 | 16.869 |
| SeasonalNaiveWeekly | 23179 | 22.780 | 41.882 | 22.754 | 20.256 |
| RandomForest | 24168 | **14.795** | 32.244 | **14.832** | **14.364** |
| XGBoost | 24168 | 15.381 | 32.004 | 15.053 | 15.559 |
| SVR | — | not evaluated | not evaluated | not evaluated | not evaluated |
| GRU | 24168 | 15.504 | 34.300 | 15.457 | 14.454 |
| TCN | 24168 | 16.394 | 30.911 | 16.563 | 16.210 |
| Transformer | 24168 | 15.921 | 37.082 | 15.830 | 16.053 |

Peak-demand error (PDE, %, relative error of the horizon maximum), S_avg RMSE (kVA) and R2, same windows:

| Model | PDE_P % | PDE_S % | S_avg RMSE kVA | S_avg R2 |
|---|---|---|---|---|
| Persistence | 27.779 | 26.308 | 22.831 | 0.4055 |
| SeasonalNaiveDaily | 18.753 | 16.538 | 16.960 | 0.6719 |
| SeasonalNaiveWeekly | 23.805 | 20.834 | 19.752 | 0.5674 |
| RandomForest | 17.967 | 18.656 | 12.949 | 0.8088 |
| XGBoost | 17.076 | 17.934 | 13.352 | 0.7967 |
| SVR | not evaluated |  |  |  |
| GRU | 13.790 | 13.198 | 13.173 | 0.8021 |
| TCN | 14.905 | 14.068 | 14.074 | 0.7741 |
| Transformer | 13.913 | 13.629 | 14.210 | 0.7697 |

### Best model per target (validation)

| Target | Lowest WAPE | WAPE % | Best deep | Best tree | Deep - tree (pp) | 95% day-block bootstrap | Reading |
|---|---|---|---|---|---|---|---|
| dEa | RandomForest | 14.795 | GRU | RandomForest | +0.708 | [+0.237, +1.209] | tree model lower |
| dEr | SeasonalNaiveDaily | 29.344 | TCN | XGBoost | -1.093 | [-2.691, +0.440] | interval includes 0 |
| P_avg | RandomForest | 14.832 | GRU | RandomForest | +0.625 | [+0.157, +1.132] | tree model lower |
| S_avg | RandomForest | 14.364 | GRU | RandomForest | +0.090 | [-0.356, +0.527] | interval includes 0 |

The bootstrap resamples whole days (262 days) of the shared paired windows, so overlapping rolling forecasts are not treated as independent. It reflects day-to-day sampling only, NOT seed-to-seed training variance (one seed per model).

GRU beats Daily seasonal-naive on 3/4 targets by WAPE (dEa, P_avg, S_avg); TCN beats Daily seasonal-naive on 3/4 targets by WAPE (dEa, P_avg, S_avg); Transformer beats Daily seasonal-naive on 3/4 targets by WAPE (dEa, P_avg, S_avg).

## Test (descriptive only)

Same definition and same pairing on the test origins. These numbers were not used to choose, stop or tune anything.

| Model | Paired windows | dEa | dEr | P_avg | S_avg |
|---|---|---|---|---|---|
| Persistence | 24934 | 21.896 | 36.716 | 21.877 | 21.731 |
| SeasonalNaiveDaily | 24934 | 17.381 | **33.395** | 17.356 | 17.130 |
| SeasonalNaiveWeekly | 24321 | 23.657 | 54.252 | 23.640 | 22.452 |
| RandomForest | 24934 | **15.201** | 42.468 | **15.300** | **15.369** |
| XGBoost | 24934 | 16.188 | 41.417 | 15.876 | 16.240 |
| SVR | — | not evaluated | not evaluated | not evaluated | not evaluated |
| GRU | 24934 | 16.085 | 39.047 | 16.017 | 15.748 |
| TCN | 24934 | 17.438 | 35.246 | 17.489 | 17.209 |
| Transformer | 24934 | 16.877 | 40.250 | 16.794 | 16.962 |

## Cost

| Model | Family | Parameters | Fit s | Predict s (val) | Predict s (test) | Peak RSS MB | Peak GPU MB | Epochs | Best epoch | Stopped by |
|---|---|---|---|---|---|---|---|---|---|---|
| GRU | recurrent | 202,752 | 27.8 | 0.39 | 0.34 | 2524 | 981 | 20 | 12 | early_stopping |
| TCN | convolutional | 213,184 | 42.2 | 1.08 | 1.04 | 2745 | 1203 | 13 | 5 | early_stopping |
| Transformer | attention | 163,648 | 10.1 | 0.16 | 0.10 | 2527 | 137 | 16 | 8 | early_stopping |

`Fit s` is the harness-timed `fit` call: all epochs, per-epoch validation passes and CUDA warm-up. `Predict s` times only `model.predict` on 25,124 validation / 25,500 test origins (GPU, results copied to host). Peak RSS is the worker process high-water mark (host memory, includes the CUDA context); peak GPU is the maximum allocated tensor memory. Parameters are all trainable weights, which is not comparable with the stored-split counts reported for trees.

## Learning curves

Train loss is the mean Huber loss over the epoch with dropout on; validation loss is the Huber loss over all validation origins with dropout off (scaled units; the lower, the better). The two are not directly comparable as a generalisation gap because of dropout and because validation is a later period.

### GRU

Train `█▃▂▂▂▂▂▂▂▂▁▁▁▁▁▁▁▁▁▁` 0.2589 -> 0.0398; validation `█▆▄▂▁▁▁▁▁▁▁▁▁▁▁▁▂▁▂▂` 0.1532 -> 0.0750; best epoch 12 of 20 (val loss 0.0664); stopped by `early_stopping`.

<details><summary>Per-epoch table</summary>

| Epoch | Train loss | Val loss | Val MAE (scaled) | lr | Elapsed s |
|---|---|---|---|---|---|
| 1 | 0.2589 | 0.1532 | 0.4186 | 7.2e-04 | 3 |
| 2 | 0.1066 | 0.1292 | 0.3921 | 1.0e-03 | 4 |
| 3 | 0.0835 | 0.0990 | 0.3331 | 1.0e-03 | 6 |
| 4 | 0.0751 | 0.0825 | 0.2942 | 1.0e-03 | 7 |
| 5 | 0.0699 | 0.0722 | 0.2709 | 1.0e-03 | 8 |
| 6 | 0.0653 | 0.0688 | 0.2623 | 1.0e-03 | 10 |
| 7 | 0.0609 | 0.0713 | 0.2700 | 1.0e-03 | 11 |
| 8 | 0.0584 | 0.0680 | 0.2614 | 1.0e-03 | 12 |
| 9 | 0.0555 | 0.0677 | 0.2611 | 1.0e-03 | 13 |
| 10 | 0.0562 | 0.0688 | 0.2634 | 1.0e-03 | 15 |
| 11 | 0.0526 | 0.0691 | 0.2631 | 1.0e-03 | 16 |
| 12 | 0.0509 | 0.0664 | 0.2548 | 1.0e-03 | 17 |
| 13 | 0.0498 | 0.0712 | 0.2677 | 1.0e-03 | 19 |
| 14 | 0.0483 | 0.0665 | 0.2568 | 1.0e-03 | 20 |
| 15 | 0.0470 | 0.0713 | 0.2661 | 1.0e-03 | 21 |
| 16 | 0.0445 | 0.0721 | 0.2677 | 5.0e-04 | 23 |
| 17 | 0.0434 | 0.0727 | 0.2687 | 5.0e-04 | 24 |
| 18 | 0.0424 | 0.0725 | 0.2674 | 5.0e-04 | 25 |
| 19 | 0.0406 | 0.0742 | 0.2708 | 2.5e-04 | 26 |
| 20 | 0.0398 | 0.0750 | 0.2730 | 2.5e-04 | 28 |

</details>

### TCN

Train `█▃▂▂▁▁▁▁▁▁▁▁▁` 0.3287 -> 0.0454; validation `█▅▃▂▁▁▁▁▁▁▁▁▁` 0.1692 -> 0.0768; best epoch 5 of 13 (val loss 0.0708); stopped by `early_stopping`.

<details><summary>Per-epoch table</summary>

| Epoch | Train loss | Val loss | Val MAE (scaled) | lr | Elapsed s |
|---|---|---|---|---|---|
| 1 | 0.3287 | 0.1692 | 0.4396 | 7.2e-04 | 5 |
| 2 | 0.1070 | 0.1276 | 0.3798 | 1.0e-03 | 8 |
| 3 | 0.0810 | 0.0984 | 0.3292 | 1.0e-03 | 11 |
| 4 | 0.0703 | 0.0783 | 0.2795 | 1.0e-03 | 14 |
| 5 | 0.0649 | 0.0708 | 0.2637 | 1.0e-03 | 17 |
| 6 | 0.0612 | 0.0719 | 0.2646 | 1.0e-03 | 20 |
| 7 | 0.0582 | 0.0762 | 0.2738 | 1.0e-03 | 24 |
| 8 | 0.0556 | 0.0731 | 0.2655 | 1.0e-03 | 27 |
| 9 | 0.0512 | 0.0727 | 0.2654 | 5.0e-04 | 30 |
| 10 | 0.0497 | 0.0765 | 0.2693 | 5.0e-04 | 33 |
| 11 | 0.0482 | 0.0763 | 0.2721 | 5.0e-04 | 36 |
| 12 | 0.0464 | 0.0749 | 0.2661 | 2.5e-04 | 39 |
| 13 | 0.0454 | 0.0768 | 0.2716 | 2.5e-04 | 42 |

</details>

### Transformer

Train `█▃▂▂▂▂▁▁▁▁▁▁▁▁▁▁` 0.3211 -> 0.0547; validation `█▅▃▂▁▁▁▁▁▂▂▂▂▂▂▂` 0.1704 -> 0.0877; best epoch 8 of 16 (val loss 0.0739); stopped by `early_stopping`.

<details><summary>Per-epoch table</summary>

| Epoch | Train loss | Val loss | Val MAE (scaled) | lr | Elapsed s |
|---|---|---|---|---|---|
| 1 | 0.3211 | 0.1704 | 0.4484 | 3.6e-04 | 2 |
| 2 | 0.1304 | 0.1287 | 0.3848 | 5.0e-04 | 3 |
| 3 | 0.0969 | 0.1003 | 0.3329 | 5.0e-04 | 3 |
| 4 | 0.0854 | 0.0839 | 0.2963 | 5.0e-04 | 4 |
| 5 | 0.0799 | 0.0794 | 0.2832 | 5.0e-04 | 4 |
| 6 | 0.0757 | 0.0776 | 0.2776 | 5.0e-04 | 5 |
| 7 | 0.0722 | 0.0781 | 0.2805 | 5.0e-04 | 5 |
| 8 | 0.0693 | 0.0739 | 0.2717 | 5.0e-04 | 6 |
| 9 | 0.0661 | 0.0781 | 0.2791 | 5.0e-04 | 6 |
| 10 | 0.0643 | 0.0814 | 0.2860 | 5.0e-04 | 7 |
| 11 | 0.0617 | 0.0900 | 0.3015 | 5.0e-04 | 8 |
| 12 | 0.0589 | 0.0810 | 0.2856 | 2.5e-04 | 8 |
| 13 | 0.0580 | 0.0826 | 0.2894 | 2.5e-04 | 9 |
| 14 | 0.0570 | 0.0820 | 0.2891 | 2.5e-04 | 9 |
| 15 | 0.0554 | 0.0831 | 0.2898 | 1.3e-04 | 10 |
| 16 | 0.0547 | 0.0877 | 0.2978 | 1.3e-04 | 10 |

</details>

## Honest limits

- **One seed per model, no hyperparameter search.** Architectures and learning rates were fixed in advance; a different seed or tuned settings could reorder close results. Gaps of a few tenths of a point are not interpretable.
- **Overfitting, not the time budget, was the binding limit.** GRU: best epoch 12 of 20, 28 s; TCN: best epoch 5 of 13, 42 s; Transformer: best epoch 8 of 16, 10 s. Every run stopped by early stopping, far inside the 15-minute cap; validation loss bottomed early and then rose while train loss kept falling. Training used every 4th eligible origin (as instructed); more origins, stronger regularisation or tuning were not tried, so these results are a first-pass baseline per family, not the best each family can do.
- **Validation is not an unbiased estimate for these models:** it chose the early-stopping epoch. Only the test split is untouched by that choice, and it is descriptive.
- **No future calendar input.** The deep models see only the 672 past steps (the specified X[672,11]); the tree models were given known future calendar features (including the reconstructed non-working-day flag) for each target step. The deep models can infer clock and weekday from the last input row but cannot see an upcoming holiday, so any gap on non-working days is partly an input difference, not purely a family difference.
- **Different parameter and cost semantics.** Trainable weights versus stored tree/support-vector entries; GPU versus 2 CPU threads. Fit times are not a like-for-like efficiency ranking.
- **The SVR did not complete within its budget** and has no forecast, so it is shown as not evaluated.
- **Single temporal split, single site.** Results do not establish how the models generalise to other periods or meters; the non-working-day labels remain reconstructed, not official.
- **fp16 autocast and cuDNN** make runs repeatable in practice but not guaranteed bit-identical across hardware.
- Model weights were not persisted (outside the allowed write scope); predictions are, so every number here is reproducible from the Parquets but a model cannot be re-queried without retraining.

Peak behaviour is analysed separately in [PEAK_SHRINKAGE.md](PEAK_SHRINKAGE.md).

# Follow-up: stronger recipe (_v2) and peak-aware variant (_peak)

Run `20261208T132236Z_9c1de1b5`; the rows of run `20261208T130435Z_18a534db` are unchanged. Same harness, same Daily-paired origins, same 35-column schema. Benchmark rows are the **median seed by validation S_avg WAPE** (lower median for an even count); the tables below give mean ± std over all seeds that ran. Test is descriptive only.

## v1 convergence (why all three stopped within 42 s)

| Model | Epochs run | Best epoch | Patience used | Best val loss | Train / val at best | Train / val at stop | Fit s | s / epoch |
|---|---|---|---|---|---|---|---|---|
| GRU | 20 | 12 | 8 / 8 | 0.0664 | 0.0509 / 0.0664 | 0.0398 / 0.0750 | 27.8 | 1.39 |
| TCN | 13 | 5 | 8 / 8 | 0.0708 | 0.0649 / 0.0708 | 0.0454 / 0.0768 | 42.2 | 3.25 |
| Transformer | 16 | 8 | 8 / 8 | 0.0739 | 0.0693 / 0.0739 | 0.0547 / 0.0877 | 10.1 | 0.63 |

Each epoch took only 0.6-3.2 s (every 4th origin = 18,410 windows, 72 steps) and validation loss bottomed at epoch 5-12. Patience 8 then ended each run 8 epochs later, while train loss kept falling and validation loss rose: an overfit/shift stop, not a time or budget stop.

## v2 recipe

Stride 1 (every eligible train origin), patience 8, max 80 epochs, cosine learning rate with 300-step warm-up to 1e-05, dropout 0.1, weight decay 0.01, gradient clip 1.0, fp16 autocast with float32 head, cap 8 min per run, seeds [2026, 2027, 2028]. The cosine is planned after epoch 2 over the epochs that fit the remaining cap (at most 80), so a time-limited run still anneals fully. Total fit time of all runs: 11.3 min of a 60-min GPU budget. plan after seed 1: 3 main seed(s), up to 3 peak seed(s); seed-1 fit seconds {'GRU': 49.237785452001845, 'TCN': 96.51991826399899, 'Transformer': 21.115728218996082}; best v2 model GRU; GPU seconds spent 530; peak seeds planned 3.

| Model | Seeds | Seed ids | Epochs run | Cosine planned (epochs) | Best epoch | Steps to best | lr at stop / base | Stopped by | Fit s |
|---|---|---|---|---|---|---|---|---|---|
| GRU_v2 | 3 | 2026, 2027, 2028 | 11.0 ± 0.0 | 80 ± 0 | 3.0 ± 0.0 | 864 | 95% | early_stopping | 49.3 ± 0.1 |
| TCN_v2 | 3 | 2026, 2027, 2028 | 10.3 ± 0.6 | 48 ± 0 | 2.3 ± 0.6 | 672 | 89% | early_stopping | 99.7 ± 5.4 |
| Transformer_v2 | 3 | 2026, 2027, 2028 | 13.3 ± 5.8 | 80 ± 0 | 5.3 ± 5.8 | 1536 | 93% | early_stopping | 27.7 ± 11.2 |
| GRU_peak | 3 | 2026, 2027, 2028 | 11.0 ± 0.0 | 80 ± 0 | 3.0 ± 0.0 | 864 | 95% | early_stopping | 49.5 ± 0.2 |

`Steps to best` = best epoch x steps per epoch (288 at stride 1, 72 at stride 4). v1 steps to best: GRU 864, TCN 360, Transformer 576. Validation therefore peaked after about the same number of optimiser steps whether or not 4x more (heavily overlapping, one-step-shifted) windows were available per epoch, and early stopping ended each run while the cosine schedule was still near its starting rate; the schedule never annealed, so the 'cosine' part of the recipe was not really tested.

### Validation WAPE (%), mean ± std over seeds (paired origins)

| Model | Seeds | dEa | dEr | P_avg | S_avg | PDE_S % | Peak ratio (S) |
|---|---|---|---|---|---|---|---|
| GRU_v2 | 3 | 15.966 ± 0.461 | 35.471 ± 0.255 | 15.953 ± 0.487 | 15.188 ± 0.274 | 12.909 ± 0.190 | 0.886 ± 0.008 |
| TCN_v2 | 3 | 16.200 ± 0.230 | 34.828 ± 1.569 | 16.226 ± 0.214 | 15.949 ± 0.285 | 13.658 ± 0.611 | 0.895 ± 0.024 |
| Transformer_v2 | 3 | 16.620 ± 0.702 | 37.858 ± 4.012 | 16.555 ± 0.686 | 15.949 ± 1.033 | 13.928 ± 0.895 | 0.869 ± 0.016 |
| GRU_peak | 3 | 15.864 ± 0.219 | 35.021 ± 2.550 | 15.878 ± 0.060 | 15.445 ± 0.586 | 11.621 ± 0.528 | 0.918 ± 0.019 |

The std is across training seeds only (sample std, n-1); with 2-3 seeds it is itself a rough number.

### v1 vs v2 vs _peak vs trees (validation, median-seed benchmark rows, paired origins)

WAPE % per target, PDE %, and the peak ratio mean(max pred S)/mean(max true S) overall and in the top-demand quartile Q4 (1.0 = unbiased). Best WAPE/PDE per column in bold. Trees are the single-fit models of the earlier run.

| Model | WAPE dEa | WAPE dEr | WAPE P_avg | WAPE S_avg | PDE_P | PDE_S | Ratio S | Ratio S, Q4 |
|---|---|---|---|---|---|---|---|---|
| RandomForest | **14.795** | 32.244 | **14.832** | **14.364** | 17.967 | 18.656 | 0.787 | 0.733 |
| XGBoost | 15.381 | 32.004 | 15.053 | 15.559 | 17.076 | 17.934 | 0.806 | 0.752 |
| GRU | 15.504 | 34.300 | 15.457 | 14.454 | 13.790 | 13.198 | 0.886 | 0.832 |
| GRU_v2 | 15.530 | 35.763 | 15.487 | 15.046 | 13.332 | 13.005 | 0.890 | 0.838 |
| GRU_peak | 15.672 | 35.724 | 15.810 | 15.525 | **12.414** | **11.813** | 0.924 | 0.898 |
| TCN | 16.394 | **30.911** | 16.563 | 16.210 | 14.905 | 14.068 | 0.881 | 0.801 |
| TCN_v2 | 16.143 | 33.799 | 16.162 | 15.927 | 14.498 | 13.434 | 0.890 | 0.822 |
| Transformer | 15.921 | 37.082 | 15.830 | 16.053 | 13.913 | 13.629 | 0.868 | 0.815 |
| Transformer_v2 | 16.054 | 40.547 | 15.974 | 15.565 | 14.298 | 13.203 | 0.875 | 0.800 |

### Peak-aware variant vs the same model without it

`GRU_peak` = `GRU_v2` recipe with the Huber loss plus an extra term on the top-decile targets: for P_avg and S_avg, every target element at or above the train-set p90 of that channel (scaled space) gets weight 1 + 3 = 4; all other elements weight 1. The validation objective used for early stopping is the same weighted loss. Mean ± std over seeds.

| Split | Model | Seeds | PDE_S % | PDE_P % | WAPE S_avg | WAPE dEa | Peak ratio (S) | Ratio, Q4 |
|---|---|---|---|---|---|---|---|---|
| val | GRU_v2 | 3 | 12.909 ± 0.190 | 14.028 ± 0.636 | 15.188 ± 0.274 | 15.966 ± 0.461 | 0.886 ± 0.008 | 0.824 ± 0.015 |
| val | GRU_peak | 3 | 11.621 ± 0.528 | 12.754 ± 0.502 | 15.445 ± 0.586 | 15.864 ± 0.219 | 0.918 ± 0.019 | 0.885 ± 0.015 |
| test | GRU_v2 | 3 | 13.751 ± 0.417 | 14.346 ± 0.461 | 16.219 ± 0.446 | 16.385 ± 0.594 | 0.888 ± 0.014 | 0.828 ± 0.019 |
| test | GRU_peak | 3 | 13.148 ± 0.287 | 13.884 ± 0.169 | 16.199 ± 0.231 | 16.258 ± 0.195 | 0.931 ± 0.019 | 0.870 ± 0.013 |

**Result.** On validation the peak-aware loss changes PDE_S from 12.91% to 11.62% (-1.29 pp), the overall S peak ratio from 0.886 to 0.918 and the top-quartile ratio from 0.824 to 0.885, at a cost of +0.26 pp S_avg WAPE and -0.10 pp dEa WAPE. On test (descriptive): PDE_S 13.75% -> 13.15%, ratio 0.888 -> 0.931, S WAPE -0.02 pp.

Train p90 thresholds (physical): P_avg 102.7 kW, S_avg 108.2 kVA.

### Reading

- GRU_v2 vs GRU (median seed, val WAPE): better on 0/4 targets (none); mean change +0.53 pp (negative = v2 better).
- TCN_v2 vs TCN (median seed, val WAPE): better on 3/4 targets (dEa, P_avg, S_avg); mean change +0.49 pp (negative = v2 better).
- Transformer_v2 vs Transformer (median seed, val WAPE): better on 1/4 targets (S_avg); mean change +0.81 pp (negative = v2 better).
- dEa: best v2 `GRU_v2` 15.530% vs best tree `RandomForest` 14.795%.
- dEr: best v2 `TCN_v2` 33.799% vs best tree `XGBoost` 32.004%.
- P_avg: best v2 `GRU_v2` 15.487% vs best tree `RandomForest` 14.832%.
- S_avg: best v2 `GRU_v2` 15.046% vs best tree `RandomForest` 14.364%.

## v2 learning curves (median seed)

### GRU_v2 (seed 2026)

Train `█▃▃▂▂▂▁▁▁▁▁` 0.1624 -> 0.0252; validation `█▂▁▂▃▄▄▅▄▄▅` 0.1087 -> 0.0883; best epoch 3 of 11 (cosine planned over 80 epochs); stopped by `early_stopping`; fit 49 s.

<details><summary>Per-epoch table</summary>

| Epoch | Train loss | Val loss | Val plain Huber | Val MAE (scaled) | lr | Elapsed s |
|---|---|---|---|---|---|---|
| 1 | 0.1624 | 0.1087 | 0.1087 | 0.3574 | 9.6e-04 | 6 |
| 2 | 0.0682 | 0.0718 | 0.0718 | 0.2699 | 1.0e-03 | 10 |
| 3 | 0.0553 | 0.0675 | 0.0675 | 0.2611 | 1.0e-03 | 15 |
| 4 | 0.0496 | 0.0717 | 0.0717 | 0.2694 | 9.9e-04 | 19 |
| 5 | 0.0434 | 0.0781 | 0.0781 | 0.2782 | 9.9e-04 | 23 |
| 6 | 0.0371 | 0.0840 | 0.0840 | 0.2856 | 9.9e-04 | 28 |
| 7 | 0.0323 | 0.0868 | 0.0868 | 0.2929 | 9.8e-04 | 32 |
| 8 | 0.0297 | 0.0886 | 0.0886 | 0.2966 | 9.8e-04 | 36 |
| 9 | 0.0277 | 0.0878 | 0.0878 | 0.2931 | 9.7e-04 | 41 |
| 10 | 0.0264 | 0.0846 | 0.0846 | 0.2880 | 9.6e-04 | 45 |
| 11 | 0.0252 | 0.0883 | 0.0883 | 0.2928 | 9.5e-04 | 49 |

</details>

### TCN_v2 (seed 2027)

Train `█▃▂▂▂▁▁▁▁▁` 0.1865 -> 0.0281; validation `█▁▂▂▃▄▃▄▄▄` 0.1045 -> 0.0836; best epoch 2 of 10 (cosine planned over 48 epochs); stopped by `early_stopping`; fit 97 s.

<details><summary>Per-epoch table</summary>

| Epoch | Train loss | Val loss | Val plain Huber | Val MAE (scaled) | lr | Elapsed s |
|---|---|---|---|---|---|---|
| 1 | 0.1865 | 0.1045 | 0.1045 | 0.3383 | 9.6e-04 | 11 |
| 2 | 0.0649 | 0.0712 | 0.0712 | 0.2660 | 1.0e-03 | 21 |
| 3 | 0.0527 | 0.0752 | 0.0752 | 0.2732 | 9.9e-04 | 30 |
| 4 | 0.0449 | 0.0763 | 0.0763 | 0.2729 | 9.8e-04 | 40 |
| 5 | 0.0394 | 0.0829 | 0.0829 | 0.2831 | 9.7e-04 | 49 |
| 6 | 0.0356 | 0.0851 | 0.0851 | 0.2849 | 9.6e-04 | 59 |
| 7 | 0.0328 | 0.0828 | 0.0828 | 0.2828 | 9.5e-04 | 68 |
| 8 | 0.0308 | 0.0848 | 0.0848 | 0.2851 | 9.3e-04 | 78 |
| 9 | 0.0293 | 0.0840 | 0.0840 | 0.2826 | 9.2e-04 | 87 |
| 10 | 0.0281 | 0.0836 | 0.0836 | 0.2805 | 9.0e-04 | 97 |

</details>

### Transformer_v2 (seed 2026)

Train `█▃▂▂▂▁▁▁▁▁` 0.2043 -> 0.0401; validation `█▁▂▃▂▄▄▄▄▃` 0.1078 -> 0.0870; best epoch 2 of 10 (cosine planned over 80 epochs); stopped by `early_stopping`; fit 21 s.

<details><summary>Per-epoch table</summary>

| Epoch | Train loss | Val loss | Val plain Huber | Val MAE (scaled) | lr | Elapsed s |
|---|---|---|---|---|---|---|
| 1 | 0.2043 | 0.1078 | 0.1078 | 0.3505 | 4.8e-04 | 4 |
| 2 | 0.0795 | 0.0768 | 0.0768 | 0.2779 | 5.0e-04 | 6 |
| 3 | 0.0666 | 0.0819 | 0.0819 | 0.2879 | 5.0e-04 | 8 |
| 4 | 0.0589 | 0.0841 | 0.0841 | 0.2903 | 5.0e-04 | 10 |
| 5 | 0.0535 | 0.0820 | 0.0820 | 0.2899 | 5.0e-04 | 11 |
| 6 | 0.0495 | 0.0911 | 0.0911 | 0.3037 | 4.9e-04 | 13 |
| 7 | 0.0467 | 0.0880 | 0.0880 | 0.3000 | 4.9e-04 | 15 |
| 8 | 0.0441 | 0.0908 | 0.0908 | 0.3051 | 4.9e-04 | 17 |
| 9 | 0.0425 | 0.0886 | 0.0886 | 0.2999 | 4.8e-04 | 19 |
| 10 | 0.0401 | 0.0870 | 0.0870 | 0.2980 | 4.8e-04 | 21 |

</details>

### GRU_peak (seed 2026)

Train `█▃▃▂▂▁▁▁▁▁▁` 0.2639 -> 0.0361; validation `█▁▁▁▂▃▄▄▅▄▄` 0.1551 -> 0.1218; best epoch 3 of 11 (cosine planned over 80 epochs); stopped by `early_stopping`; fit 49 s.

<details><summary>Per-epoch table</summary>

| Epoch | Train loss | Val loss | Val plain Huber | Val MAE (scaled) | lr | Elapsed s |
|---|---|---|---|---|---|---|
| 1 | 0.2639 | 0.1551 | 0.1148 | 0.3659 | 9.6e-04 | 6 |
| 2 | 0.1093 | 0.1005 | 0.0732 | 0.2732 | 1.0e-03 | 10 |
| 3 | 0.0897 | 0.0981 | 0.0707 | 0.2638 | 1.0e-03 | 15 |
| 4 | 0.0752 | 0.0987 | 0.0707 | 0.2653 | 9.9e-04 | 19 |
| 5 | 0.0617 | 0.1079 | 0.0755 | 0.2763 | 9.9e-04 | 23 |
| 6 | 0.0517 | 0.1144 | 0.0820 | 0.2862 | 9.9e-04 | 28 |
| 7 | 0.0467 | 0.1225 | 0.0874 | 0.2937 | 9.8e-04 | 32 |
| 8 | 0.0429 | 0.1227 | 0.0874 | 0.2933 | 9.8e-04 | 36 |
| 9 | 0.0397 | 0.1269 | 0.0906 | 0.3004 | 9.7e-04 | 41 |
| 10 | 0.0377 | 0.1248 | 0.0883 | 0.2933 | 9.6e-04 | 45 |
| 11 | 0.0361 | 0.1218 | 0.0850 | 0.2871 | 9.5e-04 | 49 |

</details>

## Pytest

```text
........................................................................ [ 38%]
........................................................................ [ 76%]
............................................                             [100%]
188 passed in 34.64s
```
