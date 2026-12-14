# SUP'COM Smart Grid AI, Project 2: energy forecasting and STEG billing

- Forecasts the next 24 hours (96 quarter-hours) of active energy (ΔEa), reactive energy (ΔEr), active power (P_avg) and apparent power (S_avg), from the SInERT history of July 2022 to February 2026.
- On validation, Random Forest is the most accurate on ΔEa, P_avg and S_avg (WAPE 14.80 %, 14.83 %, 14.36 %); GRU is statistically tied with it on S_avg.
- GRU predicts the 24-hour peak better than Random Forest (peak demand error 13.20 % against 18.66 %), but every learned model still underestimates it.
- The billing engine reproduces the September 2026 STEG invoice to the millime. The forecast bill is closest with the daily seasonal-naive baseline (1.46 % error), then GRU (2.23 %).
- Not established: SVR did not finish, SARIMAX was not run, the academic calendar is reconstructed, and no real invoice falls inside the data period.

Contents: [Review without running anything](#review-without-running-anything) · [Run the dashboard](#run-the-dashboard) · [Results](#results) · [Limitations](#limitations) · [Repository map and tags](#repository-map-and-tags) · [Full reproduction](#full-reproduction)

## Review without running anything

### Key results

WAPE is total absolute error divided by total actual value; lower is better. Validation is September 2024 to May 2025.

| Question | Best on validation | Compare with |
|---|---|---|
| Active energy ΔEa (WAPE) | Random Forest, 14.80 % | GRU, 15.50 % |
| Reactive energy ΔEr (WAPE) | Seasonal-naive daily, 29.34 % | TCN, 30.91 % |
| Active power P_avg (WAPE) | Random Forest, 14.83 % | GRU, 15.46 % |
| Apparent power S_avg (WAPE) | Random Forest, 14.36 % | GRU, 14.45 % |
| Peak apparent power (PDE_S) | GRU with peak-aware loss, 11.81 % | GRU, 13.20 % |
| Monthly bill (mean absolute error, 6 months from validation and test) | Seasonal-naive daily, 1.46 % | GRU, 2.23 % |

Source files: [FORECAST_DL.md](reports/FORECAST_DL.md), [PEAK_SHRINKAGE.md](reports/PEAK_SHRINKAGE.md), [BILLING.md](reports/BILLING.md), [benchmark.csv](reports/benchmark.csv), [DELTA_FACTURE.csv](reports/DELTA_FACTURE.csv).

### Dashboard screenshots

The dashboard is read-only and has six pages: History, Monthly view, Benchmark arena, Compare models, Financial and Alerts. There is no screenshot of Benchmark arena or Financial; their figures are in the [Results](#results) tables.

**History**: measured use by 15 minutes, hour or day, with gap-filled data and non-working days marked.

![History page](docs/screenshots/01_history.png)

**Monthly view**: one month, measured against the day-ahead forecasts of the chosen models.

![Monthly view page](docs/screenshots/02_monthly.png)

**Compare models**: a chosen metric and target, ranked and month by month.

![Compare models page](docs/screenshots/04_compare.png)

**Alerts**: monthly power factor, forecast demand against the subscribed power, and imputed days.

![Alerts page](docs/screenshots/06_alerts.png)

## Run the dashboard

The data is not in Git. It comes as a demo data pack: the processed meter series and the saved forecasts of every model. The dashboard needs no GPU, no model training and no access to the university machine.

You need Python 3.10 or later and an internet connection for the installation. The pack was checked with Python 3.12 on Linux and 3.13 on Windows.

**1. Download** `smartgrid-demo-data.zip` (1,503,727,913 bytes) from OneDrive into the repository root, the folder that contains `src/`.

Link: sent to the reviewer by email (OneDrive, restricted to the reviewer).

**2. Verify** the download. The SHA-256 must be `2058d6f742d4337ee8b1767d33b69da6edbc9963e4af8b95121feff4ac362584`.

```bash
sha256sum smartgrid-demo-data.zip                  # Linux
certutil -hashfile smartgrid-demo-data.zip SHA256  # Windows
```

**3. Unzip** it at the repository root. This creates `data/processed/` and `data/predictions/runs/` (27 parquet files).

```bash
unzip smartgrid-demo-data.zip   # Linux, macOS
tar -xf smartgrid-demo-data.zip # Windows (Command Prompt or PowerShell)
```

On Windows, avoid "Extract All" in Explorer: by default it adds an extra folder level.

**4. Install and launch.**

```bash
# Linux, macOS
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[dashboard]"
.venv/bin/python -m smartgrid.dashboard
```

```powershell
# Windows
py -m venv .venv
.venv\Scripts\python -m pip install -e ".[dashboard]"
.venv\Scripts\python -m smartgrid.dashboard
```

The dashboard opens at <http://127.0.0.1:8501> (or the next free port, shown in the terminal). It listens on this machine only. Stop it with Ctrl+C.

Options: `--data-dir <folder>` if you unzipped the pack somewhere else (the folder that contains `data/`), `--port N`, `--headless` (no browser).

**Optional check.** This opens every page without a browser and compares the numbers shown with the reports. It must end with `RESULT: no exception, no mismatch`.

```bash
.venv/bin/python src/smartgrid/dashboard/check.py       # Linux, macOS
.venv\Scripts\python src\smartgrid\dashboard\check.py   # Windows
```

The size and SHA-256 of every file in the pack are in [docs/DEMO_DATA_MANIFEST.md](docs/DEMO_DATA_MANIFEST.md).

## Results

### Data and protocol

- 14 meters. The main target, EM_VIRTUAL, is the sum of the two transformer boards TGBT_TR1 and TGBT_TR2: 128,544 quarter-hour rows from 2022-07-01 00:00 to 2026-02-28 23:45.
- The raw export held 135,114 rows; 3,556 empty rows and 3,072 duplicates were dropped. Energy counters are differenced once at ingestion.
- Gaps of up to 4 slots are filled linearly and gaps of 5 to 96 slots with scaled weekday profiles that match the counter totals; longer gaps stay missing. 377 EM_VIRTUAL rows (0.29 %) are imputed and flagged, and none is used as a label.
- Each forecast reads 672 steps (7 days) of 11 features (4 electrical, 7 calendar) and predicts 96 steps.

| Split | Period | Rows | Imputed share | Forecast origins |
|---|---|--:|--:|--:|
| Train | 2022-07-01 to 2024-08-31 | 76,128 | 0.39 % | 73,640 |
| Validation | 2024-09-01 to 2025-05-31 | 26,208 | 0.15 % | 25,124 |
| Test | 2025-06-01 to 2026-02-28 | 26,208 | 0.16 % | 25,500 |

Splits are chronological. Validation is used for model selection and early stopping; test is descriptive only. All tables below use the origins where both the daily seasonal-naive forecast and the model's forecast exist (24,168 on validation, 24,934 on test).

### Benchmark

Validation, WAPE in % (PDE_S: relative error of the 24-hour peak of S_avg). Best value per column in bold.

| Model | ΔEa | ΔEr | P_avg | S_avg | PDE_S | Parameters | Fit time (s) |
|---|--:|--:|--:|--:|--:|--:|--:|
| Persistence | 23.93 | 32.60 | 23.90 | 22.51 | 26.31 | 0 | 0 |
| Seasonal-naive daily | 18.20 | **29.34** | 18.16 | 16.87 | 16.54 | 0 | 0 |
| Seasonal-naive weekly | 22.78 | 41.88 | 22.75 | 20.26 | 20.83 | 0 | 0 |
| Random Forest | **14.80** | 32.24 | **14.83** | **14.36** | 18.66 | 605,624 | 4,232 |
| XGBoost | 15.38 | 32.00 | 15.05 | 15.56 | 17.93 | 36,753 | 208 |
| SVR | not evaluated | | | | | | 1,800 (budget reached) |
| GRU | 15.50 | 34.30 | 15.46 | 14.45 | **13.20** | 202,752 | 28 |
| TCN | 16.39 | 30.91 | 16.56 | 16.21 | 14.07 | 213,184 | 42 |
| Transformer | 15.92 | 37.08 | 15.83 | 16.05 | 13.63 | 163,648 | 10 |

Random Forest and XGBoost use 64 tabular features on CPU. GRU (2 layers, hidden size 128), TCN (dilated causal convolutions) and Transformer (16-step patches) have one joint output head for the four targets. Parameter counts of trees and networks are not comparable.

**Deep against trees** (validation, 95 % day-block bootstrap):

| Target | Best deep | Best tree | Deep minus tree (points) | 95 % interval | Reading |
|---|---|---|--:|---|---|
| ΔEa | GRU | Random Forest | +0.71 | [+0.24, +1.21] | Tree lower |
| ΔEr | TCN | XGBoost | −1.09 | [−2.69, +0.44] | Interval includes 0 |
| P_avg | GRU | Random Forest | +0.63 | [+0.16, +1.13] | Tree lower |
| S_avg | GRU | Random Forest | +0.09 | [−0.36, +0.53] | Interval includes 0 |

Deep models are far cheaper to fit than Random Forest (10 to 42 s against 4,232 s) and predict the validation set in about one second or less, against 51 s for Random Forest.

**Test split (descriptive only)**, WAPE in %:

| Model | ΔEa | ΔEr | P_avg | S_avg |
|---|--:|--:|--:|--:|
| Persistence | 21.90 | 36.72 | 21.88 | 21.73 |
| Seasonal-naive daily | 17.38 | **33.40** | 17.36 | 17.13 |
| Seasonal-naive weekly | 23.66 | 54.25 | 23.64 | 22.45 |
| Random Forest | **15.20** | 42.47 | **15.30** | **15.37** |
| XGBoost | 16.19 | 41.42 | 15.88 | 16.24 |
| GRU | 16.09 | 39.05 | 16.02 | 15.75 |
| TCN | 17.44 | 35.25 | 17.49 | 17.21 |
| Transformer | 16.88 | 40.25 | 16.79 | 16.96 |

**Longer training did not help.** In the first runs, validation loss was lowest after 5 to 12 epochs and then rose while training loss kept falling: overfitting, not the 15-minute budget, was the limit. A second recipe (every training window, up to 80 epochs, cosine learning rate, three seeds) gave no consistent gain. GRU got worse on S_avg (15.19 ± 0.27 % against 14.45 %). TCN and Transformer improved by 0.3 to 0.5 points on S_avg but got worse on ΔEr, and neither reached Random Forest. The first-run models remain the reference.

### Peak behaviour

Peak ratio is mean(max predicted S) / mean(max true S) over the validation windows: 1 means unbiased, below 1 means peaks are too low.

| Model | Peak ratio, all windows | Peak ratio, highest-demand quarter | PDE_S (%) |
|---|--:|--:|--:|
| Persistence | 0.693 | 0.605 | 26.31 |
| Seasonal-naive daily | 1.012 | 0.975 | 16.54 |
| Random Forest | 0.787 | 0.733 | 18.66 |
| XGBoost | 0.806 | 0.752 | 17.93 |
| GRU | 0.886 | 0.832 | 13.20 |
| TCN | 0.881 | 0.801 | 14.07 |
| Transformer | 0.868 | 0.815 | 13.63 |
| GRU, peak-aware loss | 0.924 | 0.898 | 11.81 |

- Trees predict peaks about 19 to 21 % too low on average and 25 to 27 % too low in the highest-demand quarter; the first-run deep models are about 11 to 13 % too low.
- The seasonal-naive forecast has the right peak height because it copies a real earlier day, but its timing is poorer.
- **Peak-aware loss** (extra weight on the highest P_avg and S_avg targets), compared with the same recipe without it (GRU, longer training), mean of three seeds: validation PDE_S falls from 12.91 ± 0.19 % to 11.62 ± 0.53 % and the peak ratio rises from 0.886 to 0.918; on test, 13.75 % to 13.15 % and 0.888 to 0.931. S_avg WAPE on validation rises from 15.19 % to 15.45 %. Against the first GRU, whose S_avg WAPE is 14.45 %, the accuracy cost is larger (15.53 % for the median seed).
- A maximum taken from a learned forecast is biased low and is not an unbiased peak-demand estimate. Part of the shortfall in the highest quarter is regression to the mean, so compare models with each other, not with 1.

### STEG billing and ΔFacture

**Invoice reconciliation.** The engine reproduces every line of the September 2026 medium-voltage invoice (101,065 kWh, 38,162 kvarh, cos φ 0.94, 600 kVA subscribed), and tests assert it.

| Line | Rule | Amount (TND) |
|---|---|--:|
| Energy | 101,065 kWh × 291 mill/kWh | 29,409.915 |
| Power-factor bonus | 0.5 % of energy per 0.01 of cos φ above 0.90 | −588.198 |
| Total 1 | Energy + bonus | 28,821.717 |
| Power premium (Total 2) | 5,000 mill/kVA × 600 kVA subscribed | 3,000.000 |
| VAT on consumption | 19 % of Total 1 | 5,476.126 |
| VAT on premium | 19 % of Total 2 | 570.000 |
| RTT contribution | Fixed | 3.500 |
| Municipal surtax | 10 mill/kWh, not taxed | 1,010.650 |
| Total 3 | VAT + RTT + surtax | 7,060.276 |
| **Net to pay** | Total 1 + Total 2 + Total 3 | **38,881.993** |

cos φ = kWh / √(kWh² + kvarh²) = 0.9355, rounded to 0.94. Only the subscribed power is billed. No exceedance penalty is charged because its formula is unknown; over the validation and test months the largest apparent power is 303 kVA, below the 600 kVA subscribed.

**ΔFacture.** For each month, day-ahead forecasts starting at 00:00 are placed end to end, the bill is computed from the forecast and from the measurements with the same tariff, and the two are compared. The figures below use the 6 months with at least 95 % of days covered (3 validation, 3 test); the 12 other months are kept in the CSV.

| Model | Mean absolute bill error (%) | Mean error in kWh (%) | Mean absolute error (TND) |
|---|--:|--:|--:|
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
| SVR | no result | | |

The bill is driven by total energy and the power-factor step, not by the peak. GRU beats the best tree but not the daily seasonal-naive baseline, which has almost no bias in total energy over a month. Six months is a small sample: read the order, not the decimals.

## Limitations

These results are a first benchmark on one site, one temporal split and one tariff structure.

- **SVR has no result:** its fit did not converge within the 30-minute budget.
- **SARIMAX was not run.**
- **ΔEr is the hardest target:** no learned model beats the daily seasonal-naive baseline on validation.
- **Deep models are first-pass baselines:** one seed per model in the main runs and no hyperparameter search. Gaps of a few tenths of a point are not interpretable. Validation chose their stopping epoch, so only the test split is untouched.
- **Unequal inputs:** trees receive the known future calendar; deep models see only the past 672 steps.
- **The academic calendar is reconstructed.** Only the 2026/27 calendar is official, so the non-working-day flag is not verified.
- **No invoice inside the data range:** the only invoice is dated September 2026 and the data end in February 2026. ΔFacture compares forecast bills with bills computed from measurements, not with real invoices.
- **The metered series is a sub-meter:** EM_VIRTUAL carries 20 to 90 MWh a month against 101 MWh on the invoice, so amounts are not the school's bill.
- **Tariff gaps:** time-of-use rates and the exceedance formula are unknown; only the uniform tariff is computed. The sign of reactive energy is ignored.
- **Model weights were not saved for the deep models:** their predictions are, so the numbers can be recomputed, but a model cannot be queried again without retraining.

**Next steps**, in order of value: obtain a real invoice for a month inside the data range; obtain the official 2022 to 2026 academic calendars; give the deep models the future calendar; add a direct peak or quantile model; complete SARIMAX and a scalable SVR; obtain the time-of-use rates and the exceedance formula.

## Repository map and tags

```text
configs/               tariff, calendar, split, data and tree-model settings
docs/                  screenshots, demo data manifest, reference inventory
experiments/           experiment notes
notebooks/             exploratory data analysis
reports/               written reports and result tables (source of the result figures)
scripts/               audit, ingestion, windows, baselines, tree models
src/smartgrid/data/        reading, validation, cleaning
src/smartgrid/features/    calendar, windows, tabular features
src/smartgrid/models/      baselines, trees and SVR, deep models
src/smartgrid/evaluation/  metrics and benchmark records
src/smartgrid/billing/     tariff engine, invoice test, ΔFacture
src/smartgrid/dashboard/   Streamlit application and launcher
tests/                 unit and smoke tests
```

| Tag | Content |
|---|---|
| `v0.1-dataset` | Clean dataset and leakage-safe splits |
| `v0.2-benchmark` | Baselines and tree models |
| `v1.0-final` | Deep models, billing and the first dashboard. It predates the six-page dashboard and the launcher: use `main` to run the dashboard |

Data audit and analysis: [AUDIT.md](reports/AUDIT.md), [INGESTION.md](reports/INGESTION.md), [EDA.md](reports/EDA.md), [CALENDAR.md](reports/CALENDAR.md), [WINDOWS.md](reports/WINDOWS.md). Models: [BASELINES.md](reports/BASELINES.md), [FORECAST_ML.md](reports/FORECAST_ML.md), [BENCHMARK_SCHEMA.md](reports/BENCHMARK_SCHEMA.md).

## Full reproduction

This rebuilds everything from the start. It needs the raw SInERT exports (CSV and XLSX), which are **not in Git**; place them under `data/raw/` as set in [configs/data.yaml](configs/data.yaml). The deep models also need a GPU.

```bash
python3 -m venv .venv && source .venv/bin/activate
python -m pip install -e ".[data,eda,ml,dl,dashboard,dev]"
export PYTHONPATH=src
```

Run from the repository root, in this order; each stage reads the outputs of the one before. `<rev>` is the Git commit to record.

1. Audit: `python scripts/audit_dataset.py` (see its docstring for `--extract` and `--self-test`)
2. Ingestion: `python scripts/ingest_dataset.py --splits configs/splits.yaml`
3. Windows: `python scripts/build_windows.py`
4. Baselines: `python scripts/run_baselines.py --git-commit <rev>`
5. Tree models and SVR: `python scripts/run_forecast_ml.py --phase curve`, then `--phase train`, then `--phase evaluate`; then `python scripts/report_forecast_ml.py`
6. Deep models: `python -m smartgrid.models.dl.run --root . --phase all --git-commit <rev>`, then `python -m smartgrid.models.dl.run_v2 --root . --phase all --git-commit <rev>`, then `python -m smartgrid.models.dl.run --root . --phase report`
7. Billing: `python -m smartgrid.billing.delta_facture`
8. Dashboard: `python -m smartgrid.dashboard`

Tests: `python -m pytest`.
