# SUP'COM Smart Grid AI - Project 2

> **Project plan and engineering architecture**
>
> *Evaluation approfondie, Benchmark multi-criteres et Modelisation IA pour la prediction energetique et l'estimation de la facturation de SUP'COM*

This repository is the implementation workspace for Project 2 of the SUP'COM Smart Grid assignment. Its purpose is to turn monthly SInERT exports into a reproducible forecasting benchmark, a verified STEG billing comparison, and an interactive decision-support dashboard.

The repository holds the **final implementation**: the SInERT history is ingested and audited, and a benchmark covers the six planned model families (seasonal baselines, tree models, GRU, TCN and Transformer; SVR not evaluated within its compute budget and SARIMAX not done). A billing engine reproduces the September 2026 STEG invoice and scores every model by its bill error, and a Streamlit dashboard presents the results; the written report and the demo are delivered separately from this repository.

## 1. Current state

| Area | State | Evidence |
|---|---|---|
| Scope and architecture | Done | This README; official requirements traced to PDF pp. 5-8 |
| Repository foundation | Done | Python package, module boundaries, ignores, tests |
| Stable contracts | Done | 15-minute cadence, 672-step context, 11 inputs, 4 targets |
| Raw-data ingestion | Done | [INGESTION.md](reports/INGESTION.md), [AUDIT.md](reports/AUDIT.md) |
| EDA and cleaning | Done | [EDA.md](reports/EDA.md); academic calendar is reconstructed, not official ([CALENDAR.md](reports/CALENDAR.md)) |
| Splits, features and lazy windows | Done | [WINDOWS.md](reports/WINDOWS.md) |
| Benchmark schema and baselines | Done | [BENCHMARK_SCHEMA.md](reports/BENCHMARK_SCHEMA.md), [BASELINES.md](reports/BASELINES.md) (Persistence, SeasonalNaiveDaily, SeasonalNaiveWeekly) |
| Tree models | Done, except SVR | Random Forest and XGBoost: [FORECAST_ML.md](reports/FORECAST_ML.md). **SVR not evaluated**: it hit its 1800 s compute budget without converging, so it has no scores |
| Statistical model (SARIMAX) | Not done | Planned in section 5; no implementation and no benchmark rows |
| Deep models | Done | GRU, TCN, Transformer and the `_v2` (longer training) and `GRU_peak` (peak-aware loss) variants, one representative per family: [FORECAST_DL.md](reports/FORECAST_DL.md), [PEAK_SHRINKAGE.md](reports/PEAK_SHRINKAGE.md) |
| STEG billing engine | Done (uniform tariff) | Reconciled to the September 2026 invoice; ΔFacture for all 12 evaluated models: [BILLING.md](reports/BILLING.md). Time-of-use rates are unknown, so that mode is unavailable |
| Dashboard | Done | Streamlit app in `src/smartgrid/dashboard/` (benchmark, financial, history and alerts pages) |

The percentage is no longer a planning estimate: ingestion, benchmark, billing and dashboard are built. Results are reported only in the linked `reports/*.md` files; test numbers are descriptive and were not used for selection.

## 2. Scope boundaries and decisions

### Confirmed

- Input cadence is **15 minutes** (96 samples/day).
- Initial raw working schema is `timestamp`, `Ea`, `Er`, `Pmax`, `Smax`.
- Model context is **672 steps** (7 days) with **11 variables** per step.
- The 11 inputs are 4 electrical variables plus 7 timestamp-derived calendar/cyclical variables.
- Deep-learning models jointly predict `delta_Ea`, `delta_Er`, `Pmax`, and `Smax`.
- Evaluation is chronological and leakage-safe; every model uses the same held-out periods.
- PF is deferred during initial ingestion, but remains required later for billing and alerts.
- Reusable logic belongs in `src/`; notebooks are for audit, EDA, and explanation.

### Open decisions - do not hard-code yet

- Whether `Ea` and `Er` are cumulative registers or interval energy.
- The reset/integration semantics of `Pmax` and `Smax`.
- Exact Excel column names, sheets, timestamp format, and meter identity.
- The final set of seven calendar features.
- Forecast horizon (`H=1`, `H=96`, or another supervisor-approved horizon).
- Availability and legitimate forecast-time use of weather variables.
- Effective STEG tariff option/rates and exact demand-exceedance inputs.

### Explicit non-goals for the initial delivery

- Live Modbus/device control, power-flow simulation, battery scheduling, RL, or DER dispatch.
- A database, microservices, Kubernetes, or a separate frontend.
- Uploading raw institutional data, invoices, account details, checkpoints, or secrets to Git.
- Selecting a model before a fair benchmark exists.

## 3. End-to-end architecture

```mermaid
flowchart LR
    A[Monthly SInERT Excel exports] --> B[Schema and provenance validation]
    B --> C[Semantics audit]
    C --> D[Cleaning and gap policy]
    D --> E[Canonical 15-minute dataset]
    E --> F[EDA and behavior analysis]
    E --> G[4 electrical + 7 calendar features]
    G --> H[Chronological splits]
    H --> I[672-step supervised windows]

    I --> J1[Seasonal baselines]
    I --> J2[SARIMAX]
    I --> J3[Classical ML]
    I --> J4[RNN family]
    I --> J5[CNN / TCN family]
    I --> J6[Transformer / CNN-LSTM]

    J1 & J2 & J3 & J4 & J5 & J6 --> K[Common prediction contract]
    K --> L[Accuracy, peaks, compute metrics]
    K --> M[STEG tariff engine]
    E --> M
    M --> N[Actual vs predicted invoice error]
    L --> O[Multi-criteria model ranking]
    N --> O
    F --> P[Streamlit decision-support dashboard]
    O --> P
```

### Package ownership

```mermaid
flowchart TB
    data[smartgrid.data<br/>read, validate, clean] --> features[smartgrid.features<br/>calendar, deltas, windows]
    features --> models[smartgrid.models<br/>common fit/predict outputs]
    models --> evaluation[smartgrid.evaluation<br/>physical and compute metrics]
    models --> billing[smartgrid.billing<br/>tariff ledger]
    data --> billing
    evaluation --> dashboard[smartgrid.dashboard<br/>read-only presentation]
    billing --> dashboard
```

Each layer owns one type of truth. In particular, notebooks and the dashboard consume package APIs; they do not reimplement cleaning, metrics, or billing rules.

## 4. Data and prediction contracts

### Canonical table

| Field | Unit | Initial meaning | Required audit |
|---|---:|---|---|
| `timestamp` | Tunisia local time / documented timezone | Observation time | Parsing, ordering, duplicates, gaps |
| `Ea` | kWh | Active energy `[ABS]` | Cumulative vs interval; reset/rollover |
| `Er` | kvarh | Reactive energy `[ABS]` | Cumulative vs interval; reset/rollover |
| `Pmax` | kW | Maximum active demand | Integration and reset period |
| `Smax` | kVA | Maximum apparent demand | Integration and reset period |

Original values and source provenance are preserved. Derived deltas are created only after meter semantics are demonstrated from documentation and observed data.

### Supervised interface

```text
X: [N, 672, 11]
   672 = 7 days x 96 samples/day
   11  = 4 electrical + 7 known-at-forecast-time calendar features

y: [N, H, 4]
   4 = delta_Ea, delta_Er, Pmax, Smax
   H = configurable and not yet approved
```

Candidate calendar encoding for later review: sine/cosine pairs for time-of-day, weekday, and annual position, plus `is_weekend`. Academic holidays or study/vacation periods may replace a weak feature if a trustworthy calendar is available.

### Leakage controls

1. Sort and split by time before fitting any learned transformer.
2. Fit imputation/scaling on training data only.
3. Use only information available at the forecast origin.
4. Keep validation/test periods identical across models.
5. Permit historical context across a split boundary only when it would truly be known; never cross with target labels.
6. Version the cleaned dataset and record every experiment configuration.

## 5. Benchmark design

Implementation order follows increasing complexity. A later family is not started until the common data and evaluation path works end to end.

| Order | Family | Required candidates | Purpose |
|---:|---|---|---|
| 1 | Seasonal baselines | Persistence at `t-96`, `t-672` | Pipeline correctness and minimum benchmark |
| 2 | Statistical | SARIMAX + valid calendar/weather exogenous data | Interpretable seasonal reference |
| 3 | Classical ML | Random Forest, XGBoost or LightGBM, SVR | Strong tabular baselines |
| 4 | Recurrent DL | LSTM, Bi-LSTM, GRU | Sequence representation |
| 5 | Convolutional/residual DL | CNN-1D, ResNet-1D or TCN | Efficient local/multi-scale patterns |
| 6 | Attention/hybrid DL | Vanilla Transformer, CNN-LSTM | Long-range/hybrid comparison |

All DL candidates use the same four-output target contract. If six weeks cannot support fair tuning of every named architecture, coverage will be reported transparently and reduced only with supervisor agreement.

### Evaluation matrix

| Dimension | Metrics / evidence |
|---|---|
| Global accuracy | MAE, RMSE, MAPE, R2; WAPE or sMAPE when values approach zero |
| Peak quality | PDE for active/apparent demand; peak timing where meaningful |
| Financial quality | Signed and absolute `delta_bill` in TND and percent |
| Frugality | Parameter count, training time, inference time, hardware |
| Reproducibility | Split dates, seed, config, software versions, saved predictions |

The final ranking is multi-criteria. Lowest forecasting error does not automatically mean lowest invoice error or best operational model.

## 6. Billing architecture

The billing engine is a versioned, testable ledger rather than a single formula.

```mermaid
flowchart LR
    Q[Observed or predicted interval energy] --> T[Tariff-period classifier]
    T --> E[Energy charges]
    S[Subscribed power and demand evidence] --> P[Power charge / exceedance]
    F[Verified PF evidence] --> R[PF discount or penalty]
    E & P & R --> L[Pre-tax ledger]
    L --> X[Taxes and fixed charges]
    X --> Z[Total TND]
```

Planned tariff modes are kept separate:

- **Uniform medium-voltage mode**, evidenced by the supplied September 2026 bill.
- **Time-of-use scenario**, required by the assignment and configured by effective date.

First acceptance test: reproduce the displayed September 2026 invoice components to the documented rounding precision using decimal money arithmetic. PF and 10-minute exceedance behavior will not be inferred from incompatible 15-minute readings.

## 7. Six-week execution plan

```mermaid
flowchart LR
    W1[Week 1<br/>foundation + real data audit] --> W2[Week 2<br/>EDA + features + baselines]
    W2 --> W3[Week 3<br/>SARIMAX + classical ML]
    W3 --> W4[Week 4<br/>multi-output DL families]
    W4 --> W5[Week 5<br/>billing + ranking + ablations]
    W5 --> W6[Week 6<br/>dashboard + report + demo]
```

| Week | Engineering outcome | Completion evidence | Status |
|---:|---|---|---|
| 1 | Inspect one workbook; build canonical ingestion; audit units/cadence/meter semantics | Data dictionary, validation report, ingestion tests, first audit notebook | Done: [AUDIT.md](reports/AUDIT.md), [INGESTION.md](reports/INGESTION.md) |
| 2 | Cleaning policy, EDA, 7 calendar features, temporal splits, windows, persistence | Reproducible plots, shape/leakage tests, baseline table | Done: [EDA.md](reports/EDA.md), [CALENDAR.md](reports/CALENDAR.md), [WINDOWS.md](reports/WINDOWS.md), [BASELINES.md](reports/BASELINES.md) |
| 3 | SARIMAX and classical ML benchmark | Same test period, saved configs/predictions, comparison table | Partly done: Random Forest and XGBoost in [FORECAST_ML.md](reports/FORECAST_ML.md); **SVR not evaluated (budget); SARIMAX not done** |
| 4 | Representative recurrent, convolutional, and attention/hybrid models | Four-output tests, checkpoints, parameter/time evidence | Done: GRU, TCN, Transformer, `_v2` and `GRU_peak` in [FORECAST_DL.md](reports/FORECAST_DL.md), [PEAK_SHRINKAGE.md](reports/PEAK_SHRINKAGE.md). Predictions are saved; model weights were not persisted |
| 5 | Tariff engine, invoice fixture, financial comparison, model ranking | Exact ledger test and `delta_bill` benchmark | Done (uniform tariff only): [BILLING.md](reports/BILLING.md) |
| 6 | Streamlit dashboard, documented findings, consumption recommendations | End-to-end demo, final report, clean test run | Dashboard done; the written report and demo are not recorded here |

### Milestone gates

- **M0 - Foundation ready:** repository, architecture, contracts, tests. *Reached.*
- **M1 - Data trustworthy:** meaning, cadence, missingness, resets, and meter scope documented. *Reached* ([AUDIT.md](reports/AUDIT.md), [INGESTION.md](reports/INGESTION.md)).
- **M2 - Benchmark valid:** common splits/windows and seasonal baselines verified. *Reached* ([WINDOWS.md](reports/WINDOWS.md), [BASELINES.md](reports/BASELINES.md), [BENCHMARK_SCHEMA.md](reports/BENCHMARK_SCHEMA.md)).
- **M3 - Models comparable:** required families emit the same target contract. *Partly reached:* tree and deep families do; SVR has no scores and SARIMAX is not done.
- **M4 - Financial result valid:** real invoice fixture reproduced before predicted billing. *Reached* for the uniform tariff ([BILLING.md](reports/BILLING.md)).
- **M5 - Delivery ready:** dashboard, report, recommendations, and reproducibility checks pass. *Open:* the dashboard exists; the written report and recommendations are not recorded here.

## 8. Repository layout

```text
.
├── configs/                 # Versioned experiment/tariff configs (added when decisions are made)
├── data/
│   ├── raw/                 # Immutable private inputs; ignored
│   ├── interim/             # Audit/cleaning outputs; ignored
│   └── processed/           # Model-ready datasets; ignored
├── docs/
│   └── references/          # Source inventory, never account details
├── experiments/             # Reproducible runners and small tracked summaries
├── notebooks/               # Numbered audit/EDA/explanation notebooks
├── src/smartgrid/
│   ├── data/                # Excel reader, schema, quality, cleaning
│   ├── features/            # Calendar encoding, deltas, temporal windows
│   ├── models/              # Baselines, statistical, ML, DL
│   ├── evaluation/          # Metrics, benchmark records, ranking
│   ├── billing/             # Tariff versions and invoice ledger
│   └── dashboard/           # Streamlit presentation
└── tests/                   # Unit and integration tests with synthetic fixtures
```

Folders are present as stable seams, but empty abstractions are intentionally avoided. Code is added only with its phase.

## 9. Development workflow

Branches merged into `main`:

- `feat/data-audit` - inspection of the SInERT history and data-quality report.
- `feat/data-ingestion` - canonical 15-minute grid, imputation and demand-register handling.
- `feat/eda` - observed energy behaviour and split feasibility.
- `feat/windows` - calendar features, leakage-safe splits and lazy 672 x 11 windows.
- `feat/baselines` - seasonal baselines and the physical-unit evaluation harness.
- `feat/forecast-ml` - Random Forest, XGBoost and the budgeted SVR benchmark.
- `feat/steg-billing` - STEG tariff engine, September 2026 golden invoice test and ΔFacture.
- `feat/forecast-dl` - GRU, TCN, Transformer, longer-training and peak-aware variants, peak-shrinkage diagnostic.
- `feat/dashboard` - read-only Streamlit dashboard, with the deep models added to ΔFacture.

For each branch: define acceptance checks, implement the smallest coherent slice, run tests/lint, inspect the diff, record evidence, then review before merging. Raw files and generated model artifacts are never committed.

## 10. Local setup

The foundation has no runtime third-party dependency.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m unittest discover -s tests -v
```

Install dependencies by phase rather than all at once, for example:

```bash
python -m pip install -e '.[data,eda,dev]'
```

### Run the dashboard (read-only)

```bash
python -m venv .venv && .venv/Scripts/python -m pip install streamlit plotly pandas numpy pyarrow
.venv/Scripts/streamlit run src/smartgrid/dashboard/app.py     # Linux/macOS: .venv/bin/streamlit
```

Four pages: History, Benchmark arena, Financial, Alerts. It reads local files only (`data/processed/em_virtual.parquet`,
`reports/benchmark.csv`, `data/predictions/runs/`, `reports/DELTA_FACTURE.csv`) and shows a notice for any that are missing.
Set `SMARTGRID_ROOT` to point at another checkout. Smoke test: `python -m pytest tests/test_dashboard.py`.

## 11. How to reproduce

**Data.** The raw SInERT exports (about 1.1 GB, CSV and XLSX) are not in Git. They live in `data/raw/` on the compute machine (a university VM) next to the generated `data/processed/` and `data/predictions/` folders; all three are gitignored. Only code, configs and `reports/` are versioned. Run everything from the repository root with `PYTHONPATH=src`, in an environment with numpy, pandas, pyarrow, scikit-learn, xgboost and (for the deep models) torch with a GPU.

Run the stages in this order; each reads the outputs of the one before:

1. Audit: `python scripts/audit_dataset.py` (see its docstring for `--extract` and `--self-test`)
2. Ingestion: `python scripts/ingest_dataset.py --splits configs/splits.yaml`
3. Windows: `python scripts/build_windows.py`
4. Baselines: `python scripts/run_baselines.py --git-commit <rev>`
5. Tree models and SVR: `python scripts/run_forecast_ml.py --phase <curve|train|evaluate>`, then `python scripts/report_forecast_ml.py`
6. Deep models: `python -m smartgrid.models.dl.run --root . --phase all --git-commit <rev>`, then `python -m smartgrid.models.dl.run_v2 --root . --phase all --git-commit <rev>`; `--phase report` renders `FORECAST_DL.md` and `PEAK_SHRINKAGE.md`
7. Billing: `python -m smartgrid.billing.delta_facture` (writes `reports/DELTA_FACTURE.csv`)
8. Dashboard: `streamlit run src/smartgrid/dashboard/app.py` (see section 10 for its dependencies)

Results and their definitions are in the linked `reports/*.md` files; `reports/benchmark.csv` holds every model's metrics.

## 12. Requirement traceability

| ID | Requirement | Official source | Planned evidence |
|---|---|---|---|
| SG-02/03 | Ingest, clean, impute | p. 6 | Data-quality report and tests |
| SG-04 | Behavior and load analysis | p. 6 | Reproducible EDA notebook |
| SG-05 | 672 x 11 inputs | p. 6 | Shape and leakage tests |
| SG-06 | Persistence `t-96`/`t-672` | p. 6 | Baseline benchmark |
| SG-07/08 | Six families and four-output DL | pp. 6-7 | Coverage matrix and output tests |
| SG-09/10 | Real tariff and predicted/actual bills | p. 7 | Invoice ledger fixture and TND errors |
| SG-11 | Multi-criteria evaluation | p. 7 | Shared ranking table |
| SG-12/13 | Dashboard and alerts | pp. 7-8 | Interactive demo |
| SG-14/15 | Recommendations and weekly defense | p. 8 | Decision log, weekly evidence, final report |

## 13. Sources of truth

1. Current explicit team/supervisor decisions.
2. `Uses case SG_project_oct2026.pdf`, Project 2, pp. 5-8.
3. EM24 documentation, STEG contract, and dated invoice for their respective physical/billing facts.
4. This architecture and later decision records.

If sources conflict, the conflict is recorded and resolved explicitly. No device meaning, tariff rule, data result, or model performance is invented.
