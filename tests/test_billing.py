"""STEG billing engine, golden invoice, time-of-use mode and ΔFacture. Synthetic inputs only."""

import json
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest

from smartgrid.billing import TariffNotConfigured, compute_bill, cos_phi, load_tariff
from smartgrid.billing.config import DEFAULT_PATH, parse_tariff
from smartgrid.billing.delta_facture import delta_facture, load_day_ahead, partial_months, summarize
from smartgrid.billing.engine import classify_periods, period_energy
from smartgrid.billing.golden import reconcile_golden

D = Decimal


@pytest.fixture
def tariff():
    return load_tariff()


@pytest.fixture
def tou_tariff():
    """Synthetic time-of-use rates for testing only; the shipped config deliberately has none."""
    raw = json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))
    raw["time_of_use"]["energy_mill_per_kwh"] = {"peak": "400", "day": "300", "off_peak": "200"}
    return parse_tariff(raw)


# ---- golden invoice -------------------------------------------------------------------------

def test_golden_invoice_every_line_total_and_net(tariff):
    result = reconcile_golden(tariff)
    assert result.reproduced, [(c.code, c.invoice, c.engine) for c in result.mismatches]
    assert {c.code for c in result.checks} == {
        "energy", "pf_adjustment", "tva_consumption", "power_premium", "tva_redevance", "rtt", "surtaxe",
        "total_1", "total_2", "total_3", "net",
    }
    bill = result.bill
    assert bill.amount("energy") == D("29409.915")  # 101,065 kWh x 291 mill
    assert bill.amount("pf_adjustment") == D("-588.198")  # 4 steps = 2 %
    assert bill.total_1 == D("28821.717")
    assert bill.amount("tva_consumption") == D("5476.126")  # 19 % of Total 1
    assert bill.total_2 == D("3000.000") and bill.amount("tva_redevance") == D("570.000")  # 19 % of Total 2
    assert bill.amount("rtt") == D("3.500")
    assert bill.amount("surtaxe") == D("1010.650")  # 10 mill/kWh, not taxed
    assert bill.total_3 == D("7060.276")
    assert bill.total == D("38881.993") == bill.total_1 + bill.total_2 + bill.total_3
    assert (bill.cos_phi, bill.pf_steps) == (D("0.94"), 4)


def test_golden_invoice_from_kwh_and_kvarh(tariff):
    """cos phi = kWh/sqrt(kWh^2 + kvarh^2) = 0.9355..., rounded to 2 decimals -> 0.94 -> bonus 2 %."""
    result = reconcile_golden(tariff, from_kvarh=True)
    assert cos_phi(101065, 38162) == pytest.approx(D("0.93553"), abs=D("0.00001"))
    assert result.bill.cos_phi == D("0.94") and result.bill.pf_steps == 4
    assert result.bill.amount("pf_adjustment") == D("-588.198")
    assert result.reproduced, [(c.code, c.invoice, c.engine) for c in result.mismatches]


def test_surtaxe_is_not_taxed_and_rtt_is_fixed(tariff):
    a = compute_bill(kwh=1000, cos_phi_value="0.90", tariff=tariff)
    b = compute_bill(kwh=2000, cos_phi_value="0.90", tariff=tariff)
    assert b.amount("tva_consumption") == D("110.580") == 2 * a.amount("tva_consumption")  # 19 % of 582.000
    assert a.amount("rtt") == b.amount("rtt") == D("3.500")
    assert b.amount("surtaxe") - a.amount("surtaxe") == D("10.000")
    assert a.amount("tva_redevance") == D("570.000")


# ---- uniform engine -------------------------------------------------------------------------

def test_power_factor_bonus_penalty_and_reference(tariff):
    cases = {"0.90": 0, "0.904": 0, "0.94": 4, "0.99": 9, "1.00": 10, "0.89": -1, "0.85": -5, "0.80": -10}
    for cos, steps in cases.items():
        bill = compute_bill(kwh=1000, cos_phi_value=cos, tariff=tariff)
        assert bill.pf_steps == steps, cos
        base = bill.amount("energy")
        assert bill.amount("pf_adjustment") == (-base * steps * D("0.005")).quantize(D("0.001"), "ROUND_HALF_UP"), cos


def test_cos_phi_from_monthly_energies_and_rounding(tariff):
    assert cos_phi(3, 4) == D("0.6")
    assert cos_phi(3, -4) == D("0.6")  # sign of reactive energy is ignored
    assert cos_phi(0, 0) == 1
    assert compute_bill(kwh=1000, kvarh=0, tariff=tariff).cos_phi == D("1.00")
    # 0.9449 rounds to 0.94 (4 steps), 0.945 rounds to 0.95 (5 steps)
    assert compute_bill(kwh=1000, cos_phi_value="0.9449", tariff=tariff).pf_steps == 4
    assert compute_bill(kwh=1000, cos_phi_value="0.945", tariff=tariff).pf_steps == 5


def test_decimal_money_has_no_float_noise(tariff):
    bill = compute_bill(kwh=0.1 + 0.2, cos_phi_value="0.90", tariff=tariff)  # float 0.30000000000000004
    assert bill.amount("energy") == D("0.087")
    assert all(line.amount == line.amount.quantize(D("0.001")) for line in bill.lines)


def test_subscribed_power_default_and_override(tariff):
    assert compute_bill(kwh=0, cos_phi_value="0.9", tariff=tariff).amount("power_premium") == D("3000.000")
    assert compute_bill(kwh=0, cos_phi_value="0.9", subscribed_kva=250, tariff=tariff).amount("power_premium") == D("1250.000")


def test_max_s_is_recorded_not_billed(tariff):
    inside = compute_bill(kwh=1000, cos_phi_value="0.9", max_s_kva=599, tariff=tariff)
    over = compute_bill(kwh=1000, cos_phi_value="0.9", max_s_kva=700, tariff=tariff)
    assert (inside.exceedance_kva, over.exceedance_kva) == (D(0), D(100))
    assert (inside.depassement_alert, over.depassement_alert) == (False, True)
    assert compute_bill(kwh=1, cos_phi_value="0.9", tariff=tariff).depassement_alert is None
    assert inside.total == over.total  # no exceedance rule was supplied, so none is charged


def test_inputs_are_validated(tariff):
    with pytest.raises(ValueError):
        compute_bill(kwh=1000, tariff=tariff)  # neither cos phi nor kvarh
    with pytest.raises(ValueError):
        compute_bill(cos_phi_value="0.9", tariff=tariff)  # uniform needs kwh
    with pytest.raises(ValueError):
        compute_bill(kwh=1, cos_phi_value="0.9", mode="flat", tariff=tariff)


# ---- time-of-use mode -----------------------------------------------------------------------

def test_shipped_time_of_use_refuses_to_bill_without_rates(tariff):
    assert tariff.time_of_use.status == "unconfigured"
    with pytest.raises(TariffNotConfigured):
        compute_bill(period_kwh={"peak": 1, "day": 1, "off_peak": 1}, cos_phi_value="0.9", mode="time_of_use", tariff=tariff)


def test_time_of_use_bill_and_separation_from_uniform(tou_tariff):
    periods = {"peak": 100, "day": 200, "off_peak": 300}
    bill = compute_bill(period_kwh=periods, cos_phi_value="0.94", mode="time_of_use", tariff=tou_tariff)
    assert bill.amount("energy_peak") == D("40.000")
    assert bill.amount("energy_day") == D("60.000")
    assert bill.amount("energy_off_peak") == D("60.000")
    assert bill.amount("pf_adjustment") == D("-3.200")  # 2% of 160.000
    assert bill.amount("surtaxe") == D("6.000")  # surtaxe on the 600 kWh total, rate inherited from uniform
    assert bill.amount("tva_consumption") == D("29.792")  # 19 % of Total 1 = 160.000 - 3.200
    assert bill.amount("power_premium") == D("3000.000")
    uniform = compute_bill(kwh=600, cos_phi_value="0.94", tariff=tou_tariff)
    assert uniform.amount("energy") == D("174.600") != bill.amount("energy_peak") + bill.amount("energy_day") + bill.amount("energy_off_peak")
    with pytest.raises(ValueError):
        compute_bill(period_kwh={"midnight": 1}, cos_phi_value="0.9", mode="time_of_use", tariff=tou_tariff)


def test_period_classification_is_config_driven(tou_tariff):
    starts = pd.date_range("2025-01-06 00:00", periods=96, freq="15min")  # a Monday
    names = classify_periods(starts, tou_tariff)
    assert names[0] == "off_peak" and names[4 * 7] == "day" and names[4 * 16 + 3] == "day"
    assert names[4 * 17] == "peak" and names[4 * 22] == "off_peak"
    totals = period_energy(starts, [1.0] * 96, tou_tariff)
    assert totals == {"peak": 20.0, "day": 40.0, "off_peak": 36.0}


# ---- ΔFacture -------------------------------------------------------------------------------

def _frame(model, split, days, scale=1.0, nan=False, unscored=(), pred_er=0.0, pred_s=None):
    """Constant 10 kWh/interval, no actual reactive energy, S = 40 kVA. `scale` multiplies the forecast."""
    rows = []
    for day in days:
        for origin in (pd.Timestamp(day), pd.Timestamp(day) + pd.Timedelta(hours=6)):  # 06:00 must be ignored
            truth = dict(true_dEa=[10.0] * 96, true_dEr=[0.0] * 96, true_S_avg=[40.0] * 96)
            pred = dict(pred_dEa=[10.0 * scale] * 96, pred_dEr=[pred_er] * 96,
                        pred_S_avg=[40.0 * scale if pred_s is None else pred_s] * 96)
            if nan:
                pred = {k: [float("nan")] * 96 for k in pred}
            scored = not nan and pd.Timestamp(day).strftime("%Y-%m-%d") not in unscored
            rows.append(dict(
                run_id="r", model=model, split=split, origin_index=0, origin_timestamp=origin,
                target_start=origin, target_end=origin, is_scored=scored,
                exclusion_reason="" if scored else "nonfinite_truth_or_prediction", **truth, **pred,
            ))
    return pd.DataFrame(rows)


MODELS = {
    "Perfect": {}, "Over10": {"scale": 1.1}, "Gappy": {"unscored": ("2025-01-03",)}, "Broken": {"nan": True},
}


@pytest.fixture
def run_dir(tmp_path):
    days = ["2025-01-01", "2025-01-02", "2025-01-03"]
    for model, kw in MODELS.items():
        _frame(model, "val", days, **kw).to_parquet(tmp_path / f"{model}_val.parquet")
    return tmp_path


@pytest.fixture
def month_run_dir(tmp_path):
    """January fully covered (31 days), February with 10 of 28 days."""
    days = [d.strftime("%Y-%m-%d") for d in pd.date_range("2025-01-01", "2025-01-31")]
    days += [d.strftime("%Y-%m-%d") for d in pd.date_range("2025-02-01", periods=10)]
    models = {"Perfect": {}, "Over10": {"scale": 1.1}, "Reactive": {"pred_er": 4.0}, "Hot": {"pred_s": 700.0}}
    for model, kw in models.items():
        _frame(model, "val", days, **kw).to_parquet(tmp_path / f"{model}_val.parquet")
    return tmp_path


def test_only_midnight_scored_finite_origins_are_loaded(run_dir):
    data, unavailable = load_day_ahead(run_dir)
    assert set(unavailable) == {"Broken/val"} and "nonfinite" in unavailable["Broken/val"]
    assert sorted(m for m, _ in data) == ["Gappy", "Over10", "Perfect"]
    origins, windows = data[("Perfect", "val")]
    assert len(origins) == 3 and windows["pred_dEa"].shape == (3, 96)  # the 06:00 origins are ignored


def test_delta_facture_values_and_common_days(run_dir, tariff):
    table, unavailable = delta_facture(run_dir, tariff)
    assert "Broken/val" in unavailable and "Broken" not in set(table.model)
    # Gappy cannot score 2025-01-03, so every model is billed on the 2 common days
    assert set(table.days_covered) == {2} and set(table.days_in_month) == {31}
    assert set(table.coverage) == {2 / 31} and table.partial.all()
    perfect = table[table.model == "Perfect"].iloc[0]
    assert perfect.error_tnd == 0 and perfect.actual_kwh == 1920 and perfect.actual_cos_phi == 1.0
    # Total 1 530.784 + premium 3000 + TVA 100.849 + 570.000 + RTT 3.500 + surtaxe 19.200
    assert perfect.actual_bill_tnd == pytest.approx(4224.333)
    over = table[table.model == "Over10"].iloc[0]
    assert over.pred_kwh == pytest.approx(2112) and over.pred_max_s_kva == pytest.approx(44)
    # Total 1 583.862 + 3000 + TVA 110.934 + 570.000 + 3.500 + surtaxe 21.120
    assert over.pred_bill_tnd == pytest.approx(4289.416)
    assert over.error_tnd == pytest.approx(65.083) and over.error_pct == pytest.approx(100 * 65.083 / 4224.333)
    assert over.error_energy_tnd == pytest.approx(55.872) and over.error_pf_adjustment_tnd == pytest.approx(-2.794)
    assert over.error_surtaxe_tnd == pytest.approx(1.92) and over.error_tva_tnd == pytest.approx(10.085)
    assert over.actual_bill_tnd == perfect.actual_bill_tnd  # identical actual for every model


def test_drivers_alert_and_coverage_headline(month_run_dir, tariff):
    table, _ = delta_facture(month_run_dir, tariff)
    jan = table[table.month == "2025-01"].set_index("model")
    feb = table[table.month == "2025-02"]
    assert set(jan.days_covered) == {31} and not jan.partial.any()
    assert set(feb.days_covered) == {10} and feb.partial.all()
    assert jan.loc["Over10", "kwh_error_pct"] == pytest.approx(10.0) and jan.loc["Over10", "cos_phi_error"] == 0
    assert jan.loc["Reactive", "kwh_error_pct"] == pytest.approx(0.0)
    # cos phi: 10/hypot(10, 4) = 0.9285 -> 0.93 (3 steps) against 1.00 (10 steps)
    assert jan.loc["Reactive", "cos_phi_error"] == pytest.approx(-0.07)
    assert jan.loc["Reactive", "pf_steps_error"] == -7
    assert jan.loc["Reactive", "error_tnd"] != 0  # a pure cos phi error still moves the bill
    # max S forecast above the 600 kVA subscription raises an alert, with no money attached
    assert bool(jan.loc["Hot", "pred_depassement_alert"]) and not bool(jan.loc["Hot", "actual_depassement_alert"])
    assert not jan.loc["Over10", "pred_depassement_alert"]
    assert jan.loc["Hot", "error_tnd"] == 0  # alert only: no penalty amount in the bill
    # headline keeps January only; February is listed as partial
    summary = summarize(table).set_index(["model", "split"])
    assert set(summary.months) == {1}
    assert summary.loc[("Over10", "all"), "mean_kwh_error_pct"] == pytest.approx(10.0)
    assert summary.loc[("Reactive", "all"), "mean_abs_pf_steps_error"] == 7
    partial = partial_months(table)
    assert partial.month.tolist() == ["2025-02"] and partial.days_covered.tolist() == [10]


def test_delta_facture_summary_and_time_of_use_mode(month_run_dir, tariff, tou_tariff):
    table, _ = delta_facture(month_run_dir, tariff)
    summary = summarize(table).set_index(["model", "split"])
    assert summary.loc[("Perfect", "all"), "mape_pct"] == 0
    with pytest.raises(TariffNotConfigured):
        delta_facture(month_run_dir, tariff, mode="time_of_use")
    tou, _ = delta_facture(month_run_dir, tou_tariff, mode="time_of_use")
    perfect = tou[(tou.model == "Perfect") & (tou.month == "2025-01")].iloc[0]
    # per day: 20 peak, 40 day and 36 off-peak intervals of 10 kWh (see test_period_classification), 31 days
    energy = 31 * 10 * (20 * 0.400 + 40 * 0.300 + 36 * 0.200)
    total_1 = energy * 0.95  # cos phi 1.00 -> 10 steps -> -5 %
    net = total_1 * 1.19 + 3000 * 1.19 + 3.5 + 31 * 960 * 0.010
    assert perfect.error_tnd == 0 and perfect.tariff_mode == "time_of_use"
    assert perfect.actual_bill_tnd == pytest.approx(net, abs=0.01)


def test_runs_are_pooled_and_the_newest_run_replaces_a_repeated_model(tmp_path, tariff):
    days = ["2025-01-01", "2025-01-02", "2025-01-03"]
    old, new = tmp_path / "20260101T000000Z_aaaaaaaa", tmp_path / "20260201T000000Z_bbbbbbbb"
    old.mkdir(), new.mkdir()
    _frame("Perfect", "val", days).to_parquet(old / "Perfect_val.parquet")
    _frame("Perfect", "val", days, scale=1.5).to_parquet(new / "Perfect_val.parquet")  # re-run of the same name
    _frame("Deep_v2", "val", days[:2], scale=1.1).to_parquet(new / "Deep_v2_val.parquet")  # underscore in the name
    _frame("Broken", "val", days, nan=True).to_parquet(old / "Broken_val.parquet")
    table, unavailable = delta_facture([old, new], tariff)
    assert set(table.model) == {"Perfect", "Deep_v2"} and set(unavailable) == {"Broken/val"}
    assert set(table.run_id) == {new.name}  # every row comes from the newest run holding that model
    assert set(table.days_covered) == {2}  # common days across the pooled models
    assert table[table.model == "Perfect"].iloc[0].kwh_error_pct == pytest.approx(50.0)
    single, _ = delta_facture(old, tariff)  # one directory still works and keeps its own run id
    assert set(single.run_id) == {old.name}
