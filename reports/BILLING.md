# STEG billing engine and ΔFacture

Code: `src/smartgrid/billing/` (`config.py`, `engine.py`, `golden.py`, `delta_facture.py`). Rates and invoice values: [`configs/tariff.yaml`](../configs/tariff.yaml) (JSON syntax, valid YAML 1.2, like the other configs). Tests: `tests/test_billing.py`. Output: [`DELTA_FACTURE.csv`](DELTA_FACTURE.csv).

Money is `Decimal` TND, every line rounded half-up to the millime (0.001 TND). Floats never touch a rate.

## Uniform tariff ledger (reconciled to the 09-2026 invoice)

| Line | Rule | Invoice | Engine |
|---|---|---:|---:|
| energy | 101,065 kWh × 291 mill | (implied) | 29,409.915 |
| pf_adjustment | 0.5 % of energy per 0.01 of cos φ above 0.90 (bonus < 0, penalty > 0); cos φ 0.94 → 4 steps → 2 % | −588.198 | −588.198 |
| **Total 1** | energy + pf_adjustment | 28,821.717 | 28,821.717 |
| power_premium | 5,000 mill × 600 kVA subscribed | 3,000.000 | 3,000.000 |
| **Total 2** | power premium | 3,000.000 | 3,000.000 |
| tva_consumption | 19 % × Total 1 | 5,476.126 | 5,476.126 |
| tva_redevance | 19 % × Total 2 | 570.000 | 570.000 |
| rtt | fixed contribution (config) | 3.500 | 3.500 |
| surtaxe | 10 mill × kWh, **not taxed** | 1,010.650 | 1,010.650 |
| **Total 3** | TVA ×2 + RTT + surtaxe | 7,060.276 | 7,060.276 |
| **Net** | Total 1 + Total 2 + Total 3 | **38,881.993** | **38,881.993** |

All lines, the three totals and the net are asserted exactly in `tests/test_billing.py`. A second golden test starts from 101,065 kWh and 38,162 kvarh: cos φ = kWh/√(kWh² + kvarh²) = 0.9355 → 0.94 (2 decimals, half-up) → bonus 2 % → −588.198, and reproduces the full invoice.

Assumptions not evidenced by this one invoice (config keys): cos φ rounding is half-up rather than floor (`cos_phi_rounding`); the bonus has no cap (`max_steps`); the sign of kvarh is ignored, so leading and lagging reactive energy are not distinguished.

### Peak does not enter the bill

Only the **subscribed** power (600 kVA) is billed. The maximum apparent power S is carried in the result and compared with the subscription: `depassement_alert` is true when max S > subscribed kVA. **No penalty is charged**, because the exceedance formula is unknown. Over the 18 val/test months neither actual nor forecast max S reaches 600 kVA (largest value 303 kVA), so no alert fires in this data.

## Time-of-use mode: unavailable

The mode exists (`mode="time_of_use"`; ordered hour/month/weekday rules, one rate per period; TVA, RTT, premium, surtaxe and the power-factor line as in uniform), but the invoice evidences no time-of-use rates and none were invented. The shipped config has every rate `null`, and the engine raises `TariffNotConfigured`. The period hours in the config are placeholders for the mechanism. Tests exercise the mode with synthetic rates only. **ΔFacture is therefore uniform-only** until real rates are entered.

## ΔFacture

Run `PYTHONPATH=src python -m smartgrid.billing.delta_facture` (pools **every** run under `data/predictions/runs/`: `20261115T100324Z_99daa666` baselines, RandomForest, XGBoost, SVR; `20261208T130435Z_18a534db` GRU, TCN, Transformer; `20261208T132236Z_9c1de1b5` the `_v2` "longer training" and `_peak` "peak-aware loss" variants; writes `reports/DELTA_FACTURE.csv`, 12 models × 18 months = 216 rows). `--run-dir` (repeatable) restricts the pool.

- A month is built from day-ahead windows whose origin is 00:00; one window per day tiles the month with no overlap. Other origins are ignored.
- Predicted and actual use the same days: those that every available model (all runs pooled) scored with finite values. Adding the deep-learning models left the day set unchanged, so the baseline, RandomForest and XGBoost numbers are identical to the earlier six-model table. "Actual" is the truth stored in the predictions, equal to `data/processed/em_virtual.parquet` on every window.
- Bill inputs: Σ kWh, cos φ from ΣdEa and ΣdEr, max `S_avg`; subscribed 600 kVA. `error_tnd` = predicted − actual **net** (negative = under-billed); `error_pct` is relative to the actual net.
- CSV columns: coverage (`days_covered`, `days_in_month`, `coverage`, `partial`), the drivers (`kwh_error_pct`, `cos_phi_error`, `pf_steps_error`), per-line errors (`error_energy_tnd`, `error_pf_adjustment_tnd`, `error_tva_tnd`, `error_surtaxe_tnd`), actual vs. predicted kWh, kvarh, cos φ, max S, and `*_depassement_alert`.
- All 18 months stay in the CSV. **The headline uses only months with ≥ 95 % day coverage** (6 months: 2025-03, 04, 05 in val; 2025-06, 10, 11 in test).

### Headline (6 months with ≥ 95 % coverage)

Mean absolute % error of the net bill, ranked by the pooled figure. `_v2` = longer training, `_peak` = peak-aware loss.

| Model | MAPE % (val / test / all) | Mean signed % | MAE TND | kWh error % (mean) | cos φ error (mean) | mean abs pf steps error |
|---|---|---:|---:|---:|---:|---:|
| SeasonalNaiveDaily | 1.24 / 1.69 / **1.46** | +0.10 | 273 | +0.16 | 0.000 | 0.0 |
| GRU | 1.79 / 2.67 / **2.23** | +0.53 | 437 | +2.12 | +0.025 | 2.8 |
| GRU_v2 | 2.35 / 2.44 / **2.39** | −1.00 | 479 | +0.12 | +0.025 | 2.8 |
| Transformer | 2.16 / 4.18 / **3.17** | −0.41 | 661 | +0.94 | +0.028 | 2.8 |
| GRU_peak | 2.61 / 4.36 / **3.49** | +0.30 | 671 | +1.79 | +0.027 | 3.0 |
| Transformer_v2 | 1.77 / 5.67 / **3.72** | +2.11 | 723 | +4.79 | +0.038 | 4.2 |
| RandomForest | 2.62 / 4.98 / **3.80** | −3.22 | 752 | −2.97 | +0.020 | 2.3 |
| XGBoost | 5.33 / 5.11 / **5.22** | −5.02 | 984 | −5.84 | +0.012 | 1.5 |
| TCN_v2 | 4.48 / 6.07 / **5.27** | −2.93 | 1,053 | −2.33 | +0.022 | 2.5 |
| TCN | 4.49 / 6.12 / **5.31** | −4.11 | 1,064 | −4.41 | +0.010 | 1.3 |
| Persistence | 4.69 / 9.56 / **7.13** | −7.13 | 1,422 | −9.06 | −0.005 | 0.5 |
| SeasonalNaiveWeekly | 6.84 / 8.89 / **7.86** | −0.23 | 1,526 | −0.05 | 0.000 | 2.0 |
| SVR | no result | no result | no result | no result | no result | no result |

**Best: SeasonalNaiveDaily (1.46 %). Worst: SeasonalNaiveWeekly (7.86 %).** The best deep-learning model (GRU, 2.23 %) beats the best tree (RandomForest, 3.80 %) on the bill but does not beat the best baseline (SeasonalNaiveDaily, 1.46 %). Six months (three per split) is a small sample, so read the ordering, not the decimals. The longer-training and peak-aware variants do not improve the bill over the plain models (TCN_v2 ≈ TCN, GRU_v2 and Transformer_v2 are worse).

Mean of the signed errors over the same 6 months, by driver (TND):

| Model | energy | power factor | TVA | surtaxe |
|---|---:|---:|---:|---:|
| SeasonalNaiveDaily | −5 | +1 | −1 | 0 |
| GRU | +88 | −101 | −3 | +3 |
| GRU_v2 | −137 | −95 | −44 | −5 |
| Transformer | +3 | −121 | −23 | 0 |
| GRU_peak | +106 | −116 | −2 | +4 |
| Transformer_v2 | +402 | −169 | +44 | +14 |
| RandomForest | −497 | −62 | −106 | −17 |
| XGBoost | −731 | −39 | −146 | −25 |
| TCN_v2 | −515 | −61 | −109 | −18 |
| TCN | −743 | −9 | −143 | −26 |
| Persistence | −1,214 | +54 | −220 | −42 |
| SeasonalNaiveWeekly | −118 | +3 | −22 | −4 |

- Energy error follows the kWh error one-to-one (291 mill/kWh, then TVA at 19 %); the surtaxe error is the same kWh error at 10 mill. The trees, TCN and Persistence under-forecast kWh (−2 % to −9 %) and under-bill; GRU, Transformer and `_peak` are close to unbiased, and Transformer_v2 over-forecasts (+4.8 %).
- The power-factor line is a second-order driver (a ±1 step error is 0.5 % of the energy charge), but the recurrent and attention models are the only ones with a consistent sign: their cos φ is about 0.03 too high (2.8–4.2 steps), a bonus of roughly 100–170 TND too large per month, which partly offsets their energy error.
- The fixed power premium and its TVA are 12–32 % of the actual net and dilute the percentages; the TND columns do not have this effect.
- Forecast max S has no billing effect. It is below the actual 154 kVA (mean over all 18 months) for every learned model (GRU 125, GRU_peak 133, TCN 124, Transformer 115, RandomForest 108, XGBoost 111), only the two seasonal baselines reach 154–155. This would matter once an exceedance rule exists.

### Partial months (excluded from the headline, kept in the CSV)

| Split | Month | Days covered | Coverage |
|---|---|---:|---:|
| val | 2024-09 | 27/30 | 90.0 % |
| val | 2024-10 | 28/31 | 90.3 % |
| val | 2024-11 | 28/30 | 93.3 % |
| val | 2024-12 | 22/31 | 71.0 % |
| val | 2025-01 | 26/31 | 83.9 % |
| val | 2025-02 | 21/28 | 75.0 % |
| test | 2025-07 | 28/31 | 90.3 % |
| test | 2025-08 | 28/31 | 90.3 % |
| test | 2025-09 | 27/30 | 90.0 % |
| test | 2025-12 | 28/31 | 90.3 % |
| test | 2026-01 | 29/31 | 93.5 % |
| test | 2026-02 | 23/28 | 82.1 % |

Days are missing because targets were unobserved or because a baseline could not score them (dropped for all models alike). Partial months are billed on the covered days with the full monthly premium, so their absolute bills are not full-month bills.

### Other limits

- **SVR has no ΔFacture ("no result"):** its fit did not converge within budget (`forecast_ml_SVR_fit.json`) and every prediction is non-finite.
- The meter is a sub-meter (20–90 MWh/month), not the 101 MWh/month site on the September 2026 invoice. The 600 kVA subscription is the default supplied, not a fitted value.
- Max S is the maximum of the 15-minute `S_avg` (the only S channel in the predictions), not the meter's demand register.

## Reproduce

```
PYTHONPATH=src python -m pytest tests/test_billing.py
PYTHONPATH=src python -m smartgrid.billing.delta_facture
```

Needs `numpy`, `pandas`, `pyarrow`; no YAML library.
