# Peak shrinkage diagnostic

Question: do the forecasts systematically understate the highest apparent power in a 24-hour window? For every window the horizon maximum of S_avg is taken from the truth and from the forecast (`max over the 96 steps`, the definition of Smax used throughout). The diagnostic is **mean(max predicted S) / mean(max true S)** over the paired windows. A ratio of 1 is unbiased; below 1 means predicted peaks are too low on average. Computed from the saved prediction Parquets only; no model was re-run.

Windows: the validation origins where the Daily seasonal-naive forecast and the model's own forecast are both finite (the same pairing as FORECAST_ML.md/FORECAST_DL.md). Quartiles Q1-Q4 split those windows by the TRUE horizon maximum, with cut points shared by all models; Q4 holds the highest-demand windows, where peak billing risk lies. The last column gives the same ratio for P_avg.

## Validation (selection split)

| Model | Windows | Mean max true S (kVA) | Mean max predicted S (kVA) | Ratio pred/true | Shrinkage | % windows peak too low | Q1 (lowest peaks) | Q2 | Q3 | Q4 (highest peaks) | Ratio, P_avg |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Persistence | 24,168 | 85.03 | 58.94 | **0.693** | +30.7% | 96.6 | 0.813 | 0.779 | 0.737 | 0.605 | 0.682 |
| SeasonalNaiveDaily | 24,168 | 85.03 | 86.04 | **1.012** | -1.2% | 44.9 | 1.111 | 1.022 | 1.023 | 0.975 | 1.012 |
| SeasonalNaiveWeekly | 23,179 | 85.61 | 87.74 | **1.025** | -2.5% | 47.8 | 1.116 | 1.048 | 1.003 | 1.001 | 1.024 |
| RandomForest | 24,168 | 85.03 | 66.94 | **0.787** | +21.3% | 93.2 | 0.881 | 0.854 | 0.794 | 0.733 | 0.793 |
| XGBoost | 24,168 | 85.03 | 68.52 | **0.806** | +19.4% | 87.5 | 0.871 | 0.868 | 0.830 | 0.752 | 0.813 |
| SVR | — | not evaluated |  |  |  |  |  |  |  |  |  |
| GRU | 24,168 | 85.03 | 75.37 | **0.886** | +11.4% | 74.4 | 0.983 | 0.949 | 0.895 | 0.832 | 0.899 |
| TCN | 24,168 | 85.03 | 74.91 | **0.881** | +11.9% | 69.9 | 1.000 | 0.971 | 0.906 | 0.801 | 0.885 |
| Transformer | 24,168 | 85.03 | 73.83 | **0.868** | +13.2% | 79.9 | 0.949 | 0.915 | 0.895 | 0.815 | 0.872 |
| GRU_v2 | 24,168 | 85.03 | 75.65 | **0.890** | +11.0% | 73.9 | 0.974 | 0.949 | 0.902 | 0.838 | 0.906 |
| TCN_v2 | 24,168 | 85.03 | 75.67 | **0.890** | +11.0% | 70.3 | 0.987 | 0.966 | 0.914 | 0.822 | 0.893 |
| Transformer_v2 | 24,168 | 85.03 | 74.44 | **0.875** | +12.5% | 74.3 | 0.984 | 0.947 | 0.912 | 0.800 | 0.881 |
| GRU_peak | 24,168 | 85.03 | 78.53 | **0.924** | +7.6% | 67.3 | 0.962 | 0.955 | 0.929 | 0.898 | 0.931 |

## Test (descriptive only)

| Model | Windows | Mean max true S (kVA) | Mean max predicted S (kVA) | Ratio pred/true | Shrinkage | % windows peak too low | Q1 (lowest peaks) | Q2 | Q3 | Q4 (highest peaks) | Ratio, P_avg |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Persistence | 24,934 | 112.18 | 79.83 | **0.712** | +28.8% | 96.4 | 0.844 | 0.756 | 0.719 | 0.653 | 0.711 |
| SeasonalNaiveDaily | 24,934 | 112.18 | 112.81 | **1.006** | -0.6% | 42.9 | 1.127 | 0.980 | 1.067 | 0.941 | 1.006 |
| SeasonalNaiveWeekly | 24,321 | 111.97 | 113.65 | **1.015** | -1.5% | 50.7 | 1.433 | 1.051 | 0.970 | 0.914 | 1.016 |
| RandomForest | 24,934 | 112.18 | 89.07 | **0.794** | +20.6% | 91.2 | 0.895 | 0.824 | 0.819 | 0.738 | 0.794 |
| XGBoost | 24,934 | 112.18 | 91.35 | **0.814** | +18.6% | 83.3 | 0.943 | 0.879 | 0.828 | 0.744 | 0.816 |
| SVR | — | not evaluated |  |  |  |  |  |  |  |  |  |
| GRU | 24,934 | 112.18 | 100.05 | **0.892** | +10.8% | 73.9 | 1.027 | 0.941 | 0.899 | 0.830 | 0.892 |
| TCN | 24,934 | 112.18 | 96.87 | **0.864** | +13.6% | 74.2 | 1.038 | 0.947 | 0.836 | 0.801 | 0.860 |
| Transformer | 24,934 | 112.18 | 100.04 | **0.892** | +10.8% | 70.9 | 1.080 | 0.981 | 0.910 | 0.793 | 0.888 |
| GRU_v2 | 24,934 | 112.18 | 99.96 | **0.891** | +10.9% | 72.4 | 1.010 | 0.946 | 0.888 | 0.839 | 0.895 |
| TCN_v2 | 24,934 | 112.18 | 99.10 | **0.883** | +11.7% | 71.6 | 1.021 | 0.970 | 0.871 | 0.819 | 0.876 |
| Transformer_v2 | 24,934 | 112.18 | 100.44 | **0.895** | +10.5% | 67.9 | 1.125 | 0.992 | 0.918 | 0.779 | 0.891 |
| GRU_peak | 24,934 | 112.18 | 105.67 | **0.942** | +5.8% | 60.5 | 1.052 | 0.983 | 0.961 | 0.883 | 0.938 |

## Reading

- **Every learned model underestimates the mean horizon peak on validation**: RandomForest 0.787, XGBoost 0.806, GRU 0.886, TCN 0.881, Transformer 0.868, GRU_v2 0.890, TCN_v2 0.890, Transformer_v2 0.875, GRU_peak 0.924. Least shrinkage: GRU_peak; most: RandomForest.
- The loss is largest where it matters most. In the highest-demand quartile (Q4) the ratios fall to RandomForest 0.733, XGBoost 0.752, GRU 0.832, TCN 0.801, Transformer 0.815, GRU_v2 0.838, TCN_v2 0.822, Transformer_v2 0.800, GRU_peak 0.898 (RandomForest lowest). Part of this is regression to the mean (quartiles are defined by the TRUE maximum, so any imperfect forecaster looks low in Q4 and high in Q1), so compare models with each other, not with 1.
- Persistence holds the last value flat, so its horizon maximum is just the current level: it shrinks the most and says nothing about learned peaks. The two seasonal-naive forecasts copy a real earlier profile, so their mean peak height is about right (ratio near 1, slightly above). That is unbiased height, not a better peak forecast: their peak timing is poorer on most targets (see the WAPE/PDE tables in FORECAST_ML.md and FORECAST_DL.md).
- Models trained with squared-error-type or Huber losses estimate a conditional centre of the distribution; a forecast that is right on average at each step but smooth has a lower horizon maximum than reality, because the true maximum is the largest of 96 noisy values. This is consistent with the ratios, but the table does not prove the cause.
- Consequence: Pmax/Smax derived as the maximum of a learned P_avg/S_avg forecast should be expected to be biased low. It is not an unbiased peak-demand estimate; anything billed on the peak would need a correction or a direct peak/quantile model.
- SeasonalNaiveWeekly has fewer windows (its lag-672 history is observed on fewer origins), so its row covers a slightly different set than the others.
- The diagnostic is a ratio of means, not a calibrated bias estimate. The v1 rows are single seeds and the v2 rows are the median of 2-3 seeds, so small differences between learned models should not be over-read.

## Peak-aware variant (median-seed rows)

`GRU_peak` (Huber + 3x extra weight on top-decile P_avg/S_avg targets) against `GRU_v2`. Seed-level mean ± std are in FORECAST_DL.md.

| Split | Model | Ratio S | Q1 | Q2 | Q3 | Q4 | PDE_S % | WAPE S % |
|---|---|---|---|---|---|---|---|---|
| val | GRU_v2 | 0.890 | 0.974 | 0.949 | 0.902 | 0.838 | 13.005 | 15.046 |
| val | GRU_peak | 0.924 | 0.962 | 0.955 | 0.929 | 0.898 | 11.813 | 15.525 |
| test | GRU_v2 | 0.891 | 1.010 | 0.946 | 0.888 | 0.839 | 13.711 | 16.371 |
| test | GRU_peak | 0.942 | 1.052 | 0.983 | 0.961 | 0.883 | 13.070 | 16.010 |
