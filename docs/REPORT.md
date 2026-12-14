# Project 2 — Energy forecasting benchmark and STEG billing estimation for SUP'COM

Dec 8, 2026 · @Khalifa Bouneb

## Summary

Deep-learning forecasters tie the best tree models on apparent power at a 24-hour horizon and forecast peaks better, but they do not beat the trees on energy, and the simplest baseline gives the most accurate monthly bill. The project forecasts the next 96 quarter-hours of four quantities for SUP'COM (ΔEa active energy, ΔEr reactive energy, P\_avg active power, S\_avg apparent power) and turns the forecasts into a STEG medium-voltage bill.

- **Data:** 14 SInERT meters at 15-minute cadence. The target series EM\_VIRTUAL has 128,544 rows from 2022-07-01 to 2026-02-28, of which 0.29 % are imputed. Splits are by date: train to Aug 2024, validation Sep 2024 – May 2025, test Jun 2025 – Feb 2026.
- **Accuracy (validation, WAPE):** Random Forest is lowest on ΔEa (14.80 %), P\_avg (14.83 %) and S\_avg (14.36 %). GRU is within 0.09 points on S\_avg (14.45 %); the 95 % interval includes zero. ΔEr is best predicted by the daily seasonal-naive baseline (29.34 %).
- **Peaks:** GRU has the lowest peak-demand error on S (13.2 % against 18.7 % for Random Forest). Trees underestimate the horizon peak by 19 to 21 %, GRU by about 11 %, and a peak-aware loss brings that to about 8 %.
- **Billing:** the tariff engine reproduces the September 2026 STEG invoice to the millime (net 38,881.993 TND). On 6 months with at least 95 % of days covered, the bill error is 1.46 % for the daily seasonal-naive baseline, 2.23 % for GRU and 3.80 % for Random Forest.
- **Not established:** SVR did not finish within its budget, SARIMAX was not run, the academic calendar is reconstructed, and no invoice falls inside the data range.

## Context and objectives

SUP'COM's SInERT system records electrical measurements from 14 smart meters every 15 minutes. Project 2 uses that history to forecast consumption and to estimate the resulting STEG bill, so that the school can anticipate energy, peak demand and power-factor effects.

The project covers six steps:

1. Ingest and clean the SInERT export, and describe load behaviour.
2. Forecast the next 24 hours (96 steps) of ΔEa, ΔEr, P\_avg and S\_avg, with a joint multi-output head for every deep model.
3. Benchmark model families: statistical baselines, tree ensembles, kernel regression, and recurrent, convolutional and attention networks.
4. Compare them on accuracy (WAPE, MAE, RMSE, R²), peak error (PDE), bill error (ΔFacture) and cost (parameters, fit time).
5. Reproduce the STEG medium-voltage tariff and compute the bill from forecasts.
6. Present history, benchmark, finance and alerts in a dashboard.

All steps are delivered except SARIMAX, which was planned but not run (see Limitations).

## Data and preprocessing

The export has 14 meters, and the main target is EM\_VIRTUAL, the sum of the two transformer boards TGBT\_TR1 and TGBT\_TR2. After cleaning, the series has 128,544 quarter-hour rows from 2022-07-01 00:00 to 2026-02-28 23:45, with no irregular time steps.

**Cleaning.** The raw export held 135,114 rows. 3,556 empty rows and 3,072 duplicate timestamps were dropped, and the startup period before 2022-07-01 was removed. Energy registers are cumulative counters, so they are differenced once at ingestion (ΔEa = Ea(t) − Ea(t−1)); a model cannot extrapolate a counter that grows forever. Observed ΔEr is always the signed average reactive power Q\_avg × 0.25 h. Both reactive counters are retained as cross-checks, and the forward counter is not assumed frozen; their net change (positive minus negative counter) anchors the reconstruction of reactive energy in gaps of 5 to 96 slots. S\_avg = √(P² + Q²).

**Imputation.** Gaps of up to 4 slots are filled linearly. Gaps of 5 to 96 slots use scaled weekday profiles that are forced to match the counter totals exactly. Longer gaps stay missing, and no label is ever imputed. Only 377 of 128,544 EM\_VIRTUAL rows (0.29 %) are imputed, and each is flagged `is_imputed`.

**Features and windows.** Each time step has 11 features: four electrical (ΔEa, ΔEr, P\_avg, S\_avg) and seven calendar (hour, weekday and day-of-year as sine/cosine pairs, plus a non-working-day flag). A forecast takes 672 steps (7 days) and predicts 96 steps (24 hours). Scalers are fitted on training rows only. Peaks Pmax and Smax are derived as the maximum of the forecast P\_avg and S\_avg over the horizon.

| Split | Period | Rows | Imputed share | Eligible forecast origins |
| --- | --- | --: | --: | --: |
| Train | 2022-07-01 – 2024-08-31 | 76,128 | 0.39 % | 73,640 |
| Validation | 2024-09-01 – 2025-05-31 | 26,208 | 0.15 % | 25,124 |
| Test | 2025-06-01 – 2026-02-28 | 26,208 | 0.16 % | 25,500 |

The splits are chronological, and every target step must be observed and non-imputed. Validation is used for model selection and early stopping; test is reported descriptively only.

## Models and evaluation protocol

Thirteen model variants were scored under one harness: the same windows, the same scalers and the same metrics, saved as one benchmark file (104 rows) and one predictions file per model.

| Family | Models | Notes |
| --- | --- | --- |
| Baseline | Persistence, seasonal-naive daily, seasonal-naive weekly | No parameters |
| Tree ensemble (CPU) | Random Forest, XGBoost | 64 features: 8 lags × 4 channels, 24 rolling statistics, 7 calendar features of the target time, horizon step; one pooled model per target |
| Kernel (CPU) | SVR | Exceeded its 30-minute budget; no forecast |
| Recurrent | GRU | 2 layers, hidden size 128, 202,752 parameters |
| Convolutional | TCN | Dilated causal convolutions, 213,184 parameters |
| Attention | Transformer encoder | 16-step patches, 163,648 parameters |

Every deep model reads X\[672, 11\] and outputs y\[96, 4\] through a joint linear head. Training used Huber loss in scaled space, AdamW, mixed precision and early stopping on validation. The 15-minute budget per model was never reached: each run stopped after 10 to 42 seconds.

**Metrics.** WAPE (weighted absolute percentage error: total absolute error divided by total actual value) is the primary accuracy metric, because MAPE is unreliable near zero and for the signed ΔEr. PDE (peak demand error) is the relative error of the horizon maximum, one per window. MAE, RMSE and R² are given in physical units. Cost is parameters, fit time and prediction time.

**Fair comparison.** Two WAPE definitions exist and are never mixed. The paired one scores only the origins where both the daily seasonal-naive forecast and the model forecast exist (24,168 on validation, 24,934 on test); it is used for every comparison in this report. Differences between deep and tree models are tested with a 95 % day-block bootstrap.

**One input difference.** Tree models receive the known future calendar (including the reconstructed non-working-day flag) for each target step. The deep models see only the 672 past steps, as specified.

## Benchmark results

On validation, Random Forest has the lowest error on ΔEa, P\_avg and S\_avg, the daily seasonal-naive baseline has the lowest error on ΔEr, and GRU is the best deep model on three of four targets. All values are paired-origin WAPE in %, except PDE\_S (peak demand error on S, %).

| Model | ΔEa | ΔEr | P\_avg | S\_avg | PDE\_S | Parameters | Fit time (s) |
| --- | --: | --: | --: | --: | --: | --: | --: |
| Persistence | 23.93 | 32.60 | 23.90 | 22.51 | 26.31 | 0 | 0 |
| Seasonal-naive daily | 18.20 | **29.34** | 18.16 | 16.87 | 16.54 | 0 | 0 |
| Seasonal-naive weekly | 22.78 | 41.88 | 22.75 | 20.26 | 20.83 | 0 | 0 |
| Random Forest | **14.80** | 32.24 | **14.83** | **14.36** | 18.66 | 605,624 | 4,232 |
| XGBoost | 15.38 | 32.00 | 15.05 | 15.56 | 17.93 | 36,753 | 208 |
| SVR | not evaluated |  |  |  |  |  | 1,800 (budget hit) |
| GRU | 15.50 | 34.30 | 15.46 | 14.45 | **13.20** | 202,752 | 28 |
| TCN | 16.39 | 30.91 | 16.56 | 16.21 | 14.07 | 213,184 | 42 |
| Transformer | 15.92 | 37.08 | 15.83 | 16.05 | 13.63 | 163,648 | 10 |

**Deep versus trees.** The best deep model is compared with the best tree on each target (validation, 95 % day-block bootstrap):

| Target | Best deep | Best tree | Deep minus tree (points) | 95 % interval | Reading |
| --- | --- | --- | --: | --- | --- |
| ΔEa | GRU | Random Forest | +0.71 | \[+0.24, +1.21\] | Tree lower |
| ΔEr | TCN | XGBoost | −1.09 | \[−2.69, +0.44\] | Interval includes 0 |
| P\_avg | GRU | Random Forest | +0.63 | \[+0.16, +1.13\] | Tree lower |
| S\_avg | GRU | Random Forest | +0.09 | \[−0.36, +0.53\] | Interval includes 0 |

Trees win on active energy and active power by 0.6 to 0.7 points. On apparent power and reactive energy the difference is not distinguishable from zero. No learned model beats the daily seasonal-naive baseline on ΔEr. Deep models are far cheaper to fit than Random Forest (10 to 42 s against 4,232 s) and predict the whole validation set in about one second or less, against 51 s for Random Forest.

**Test split (descriptive).** The ordering is stable: Random Forest is lowest on ΔEa (15.20 %), P\_avg (15.30 %) and S\_avg (15.37 %), GRU follows at 16.09 %, 16.02 % and 15.75 %, and the daily seasonal-naive baseline is lowest on ΔEr (33.40 %). Most learned models are about 1 point worse than on validation on S\_avg, and ΔEr error grows for every model (TCN 35.25 %, GRU 39.05 %, Random Forest 42.47 %).

**Longer training did not help.** Validation loss reached its minimum after 5 to 12 epochs and then rose while training loss kept falling, so overfitting, not the time budget, is the limit. A second recipe (patience 8, up to 80 epochs, denser training windows, dropout, three seeds) gave no consistent gain. GRU got worse on S\_avg (15.19 ± 0.27 % against 14.45 %). TCN and Transformer improved by 0.3 to 0.5 points on S\_avg but got worse on ΔEr, and none reached Random Forest. The first-run models are therefore the reference, and the second recipe is kept as a negative result.

## Peak behaviour

Every learned model underestimates the highest apparent power of a day, but deep models do it far less than trees, and a peak-aware loss reduces it further. The diagnostic is the ratio mean(max predicted S) / mean(max true S) over the validation windows: 1 means peaks are right, below 1 means they are too low.

| Model | Peak ratio (all windows) | Peak ratio (highest-demand quarter) | PDE\_S (%) |
| --- | --: | --: | --: |
| Persistence | 0.693 | 0.605 | 26.31 |
| Seasonal-naive daily | 1.012 | 0.975 | 16.54 |
| Random Forest | 0.787 | 0.733 | 18.66 |
| XGBoost | 0.806 | 0.752 | 17.93 |
| GRU | 0.886 | 0.832 | 13.20 |
| TCN | 0.881 | 0.801 | 14.07 |
| Transformer | 0.868 | 0.815 | 13.63 |
| GRU, peak-aware loss | 0.924 | 0.898 | 11.81 |

**Reading.** Trees predict peaks about 19 to 21 % too low on average, and 25 to 27 % too low on the highest-demand quarter of windows. Deep models are about 11 to 13 % too low. The seasonal-naive baseline has the right peak height because it copies a real earlier day, but its peak timing is poor, so its PDE is worse than the deep models'.

**Peak-aware loss.** The longer-training GRU recipe was rerun with an extra loss term that puts more weight on the highest P\_avg and S\_avg targets. Compared with the same recipe without it, over three seeds, PDE\_S falls from 12.91 ± 0.19 % to 11.62 ± 0.53 % on validation and from 13.75 % to 13.15 % on test; the peak ratio rises from 0.886 to 0.918 on validation and from 0.888 to 0.931 on test. The cost is small: S\_avg WAPE rises from 15.19 % to 15.45 % on validation, and ΔEa WAPE does not change meaningfully. This is a trade of a little average accuracy for better peaks. Against the first GRU, whose S\_avg WAPE is 14.45 %, the accuracy cost is larger (15.53 % for the median seed).

**Why it matters.** A maximum taken from a learned forecast is biased low and is not an unbiased peak-demand estimate. Anything billed on the peak would need a correction or a direct peak or quantile model. Quartiles are defined from the true maximum, so part of the shortfall in the highest quarter is regression to the mean; compare models with each other, not with 1.

## Billing model and ΔFacture

The billing engine reproduces the September 2026 STEG medium-voltage invoice exactly, and the bill computed from forecasts is closest to the bill computed from measurements for the daily seasonal-naive baseline (1.46 %), then GRU (2.23 %).

**Invoice reconciliation.** Every line of the invoice (101,065 kWh, 38,162 kvarh, cos φ 0.94, subscribed power 600 kVA) is reproduced to the millime by the engine and asserted in tests.

| Line | Rule | Amount (TND) |
| --- | --- | --: |
| Energy | 101,065 kWh × 291 mill/kWh | 29,409.915 |
| Power-factor bonus | 0.5 % of energy per 0.01 of cos φ above 0.90; cos φ 0.94 gives 2 % | −588.198 |
| Total 1 | Energy + bonus | 28,821.717 |
| Power premium (Total 2) | 5,000 mill/kVA × 600 kVA subscribed | 3,000.000 |
| VAT on consumption | 19 % of Total 1 | 5,476.126 |
| VAT on premium | 19 % of Total 2 | 570.000 |
| RTT contribution | Fixed | 3.500 |
| Municipal surtax | 10 mill/kWh, not taxed | 1,010.650 |
| Total 3 | VAT + RTT + surtax | 7,060.276 |
| **Net to pay** | Total 1 + Total 2 + Total 3 | **38,881.993** |

The power factor is computed from the energy meters: cos φ = kWh / √(kWh² + kvarh²) = 0.9355, rounded to 0.94 as STEG does. Only the subscribed power is billed; no penalty is charged for exceeding it because the exceedance formula is not known. The maximum apparent power in the data is 303 kVA against 600 kVA subscribed, so no exceedance alert fires.

**ΔFacture method.** For each month, day-ahead forecasts starting at 00:00 are tiled to cover the month. The bill from the forecast is compared with the bill from the measured data, using the same tariff. The headline uses the 6 months with at least 95 % of days covered (3 validation, 3 test); the 12 other months are kept in the data but excluded, because a partial month is billed on fewer days than a real one.

| Model | Mean abs. bill error (%) | Mean error in kWh (%) | Mean abs. error (TND) |
| --- | --: | --: | --: |
| Seasonal-naive daily | **1.46** | +0.16 | 273 |
| GRU | 2.23 | +2.12 | 437 |
| GRU, longer training | 2.39 | +0.12 | 479 |
| Transformer | 3.17 | +0.94 | 661 |
| GRU, peak-aware loss | 3.49 | +1.79 | 671 |
| Transformer, longer training | 3.72 | +4.79 | 723 |
| Random Forest | 3.80 | −2.97 | 752 |
| XGBoost | 5.22 | −5.84 | 984 |
| TCN, longer training | 5.27 | −2.33 | 1,053 |
| TCN | 5.31 | −4.41 | 1,064 |
| Persistence | 7.13 | −9.06 | 1,422 |
| Seasonal-naive weekly | 7.86 | −0.05 | 1,526 |
| SVR | no result |  |  |

**Reading.** The monthly bill is driven by total energy and by the power-factor step, not by the peak. The best deep model (GRU) beats the best tree (Random Forest, 3.80 %) but not the daily seasonal-naive baseline, because a month of yesterday's profile already has almost no bias in total energy. Trees underestimate energy by 3 to 6 %, which is most of their bill error. The peak-aware and longer-training variants do not improve the bill. Six months is a small sample: read the order, not the decimals.

**Scope of the tariff.** EM\_VIRTUAL uses 20 to 90 MWh per month, while the September 2026 invoice is for 101 MWh, so the series is a sub-meter of the billed site. The 600 kVA subscription is the value supplied with the invoice, not a fitted one. Only the uniform tariff is computed: the invoice shows a single day rate, so time-of-use rates are unknown and none were invented.

## Dashboard

The dashboard is a read-only Streamlit application with six pages, started with `streamlit run src/smartgrid/dashboard/app.py`. It reads the processed series, the benchmark file, the saved predictions and the billing engine, and every page still opens when a model or a file is missing.

| Page | Question it answers |
| --- | --- |
| History | How has consumption (ΔEa, ΔEr, P\_avg, S\_avg) evolved, by 15 minutes, hour or day, over any range of months, and where is data imputed or non-working? A monthly overview gives kWh, peak S\_avg, cos φ and the change against the previous month and the same month a year earlier. |
| Monthly view | For one month, how did consumption go and how did each model behave? Pick the month (validation or test), the target, the models and the resolution; measured against forecast built from one 24-hour forecast per day, daily totals or peaks, and a table of each model's error, monthly kWh and peak for that month, with the best model highlighted. |
| Benchmark arena | Which model is best on which target? Table and charts of WAPE, MAE, RMSE, R², PDE, parameters and fit time, filterable by split, channel and family; forecast against actual for a chosen 24-hour window; peak-shrinkage block; a Model inputs expander lists the 11 input features and the 64 tree features. SVR is labelled "exceeded 30-minute budget", not shown as zero. |
| Compare models | How do the models compare on the parameters I choose? Choose the split, months, target, metric, models or families and the basis (all origins as in the benchmark, or daily 00:00 origins); a ranking table, a bar chart, the metric month by month, a model-by-month heatmap and a head-to-head of two models with the months each one wins. |
| Financial | What would the bill be for a month, from actual and from forecast, line by line? Best model per month, ΔFacture table with day coverage, and the kWh and power-factor errors behind it. |
| Alerts | Power factor below 0.90 (on non-imputed rows only), forecast apparent power above 600 kVA or above 90 % of it, and days with imputed data, each explained in plain words. On the measured history it flags 4 months below 0.90; the worst, March 2025 at 0.83, corresponds to a 3.5 % penalty on that month's energy under the reconstructed tariff (Alerts page, screenshot 06). |

A check script opens every page and every month against the real data and confirms that the displayed numbers match the reports: 128 of 128 metric values agree with the deep-learning report, and 216 of 216 monthly forecast rows agree with the bill-error file.

## Limitations

The results are a first-pass benchmark on one site, one temporal split and one tariff structure; the following are not established.

- **SVR has no result.** Its fit hit the 30-minute budget without converging, so it has no forecast, no test score and no bill error.
- **SARIMAX was not run.** It is in the plan but has no implementation and no benchmark row.
- **ΔEr is the hardest target.** No learned model beats the daily seasonal-naive baseline (29.34 % on validation), and the best-deep-versus-tree interval includes zero.
- **Deep models are first-pass baselines.** One seed per model for the main runs, no hyperparameter search, and training stopped by early stopping after 10 to 42 seconds because of overfitting. Gaps of a few tenths of a point are not interpretable. Validation is not an unbiased estimate for the deep models, because it chose their stopping epoch; only the test split is untouched, and it is descriptive.
- **Unequal inputs.** Tree models receive the known future calendar; deep models see only the past 672 steps. Part of any gap on non-working days is an input difference, not a family difference. Parameter counts and fit times are also not comparable (trainable weights against stored tree entries, GPU against 2 CPU threads).
- **The academic calendar is reconstructed.** Only the 2026/27 calendar is official; the four earlier years were rebuilt from a stated structure, so the non-working-day flag is not verified.
- **No invoice inside the data range.** The only invoice is dated September 2026, while the data end in February 2026. ΔFacture therefore compares forecast bills with bills computed from measurements using the reconciled tariff, not with real invoices. Only 6 of 18 months have at least 95 % day coverage.
- **The metered series is a sub-meter.** EM\_VIRTUAL carries 20 to 90 MWh a month against 101 MWh on the invoice, so absolute bill amounts are not the school's bill.
- **Tariff gaps.** Time-of-use rates and the exceedance penalty formula are unknown, so ΔFacture is uniform-tariff only and no penalty is charged. The reactive-energy sign is ignored, so leading and lagging power factor are not distinguished.
- **Peaks.** Maxima taken from learned forecasts are biased low (see Peak behaviour); the peak is not billed in this tariff, so this affects planning, not the computed bill.
- **Model weights were not saved.** Predictions are stored, so every number here is reproducible from them, but a model cannot be queried again without retraining.

## Conclusions and next steps

For a day-ahead forecast on this site, model choice depends on the question asked: trees for average energy, deep recurrent models for peaks, and the daily seasonal-naive baseline for monthly billing.

- **Accuracy:** Random Forest is the most accurate on ΔEa, P\_avg and S\_avg by 0 to 0.7 points; GRU is statistically tied on S\_avg and costs 28 seconds to fit instead of 4,232.
- **Peaks:** GRU cuts peak-demand error by about a quarter against trees, and the peak-aware loss reduces it further for a 0.3-point loss in S\_avg WAPE against the longer-training GRU.
- **Billing:** the tariff engine matches the real invoice to the millime. The forecast bill is within about 1.5 to 4 % of the measured-data bill for the best models, and the simplest baseline is the most reliable.
- **Reactive energy:** no learned model improves on repeating yesterday.

**Next steps, in order of value:**

1. Obtain one real STEG invoice for a month inside the data range, to validate ΔFacture against a real bill.
2. Obtain the official academic calendars for 2022–2026 and re-run the benchmark.
3. Give the deep models the known future calendar, to remove the input difference with the trees.
4. Add a direct peak or quantile model, since maxima from learned forecasts are biased low.
5. Complete the missing families: SARIMAX, and SVR with a scalable approximation.
6. Obtain the time-of-use rates and the exceedance formula from the contract.
