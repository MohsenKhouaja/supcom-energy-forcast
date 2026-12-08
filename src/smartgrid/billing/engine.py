"""STEG medium-voltage tariff engine: an auditable ledger in Decimal TND (mill precision).

Ledger, reconciled to the September 2026 invoice (each line rounded to the mill):
  energy            kWh x energy rate (uniform) or sum over periods (time of use)
  pf_adjustment     0.5% of the energy charge per 0.01 of cos phi above (bonus, negative) or below
                    (penalty, positive) 0.90
  Total 1         = energy + pf_adjustment
  power_premium     premium rate x subscribed power (kVA)          = Total 2
  tva_consumption   TVA on Total 1
  tva_redevance     TVA on Total 2
  rtt               fixed contribution
  surtaxe           municipal surtaxe per kWh, not taxed
  Total 3         = the four lines above;  Net = Total 1 + Total 2 + Total 3
Peak (maximum apparent power) does not enter the bill: only the subscribed power does. The maximum
is recorded and flagged against the subscription (exceedance), but no penalty is charged: the
formula is unknown.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Dict, Iterable, Optional, Tuple

from .config import PowerFactorRule, Tariff, TariffNotConfigured, load_tariff

MILL = Decimal("0.001")
ONE_THOUSAND = Decimal(1000)
MODES = ("uniform", "time_of_use")


def dec(value) -> Decimal:
    """Exact Decimal from int/str/Decimal; floats go through repr so 0.1 stays 0.1."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (int, str)):
        return Decimal(str(value))
    return Decimal(repr(float(value)))


def money(amount: Decimal) -> Decimal:
    return amount.quantize(MILL, rounding=ROUND_HALF_UP)


def mill_to_tnd(mill: Decimal) -> Decimal:
    return money(mill / ONE_THOUSAND)


@dataclass(frozen=True)
class Line:
    code: str
    label: str
    quantity: Decimal
    unit: str
    rate: Decimal
    amount: Decimal  # TND, 3 decimals


@dataclass(frozen=True)
class Bill:
    mode: str
    lines: Tuple[Line, ...]
    cos_phi: Decimal
    pf_steps: int
    max_s_kva: Optional[Decimal]
    subscribed_kva: Decimal
    exceedance_kva: Optional[Decimal]

    @property
    def total_1(self) -> Decimal:
        return sum((l.amount for l in self.lines if l.code.startswith("energy") or l.code == "pf_adjustment"), Decimal("0.000"))

    @property
    def total_2(self) -> Decimal:
        return self.amount("power_premium")

    @property
    def total_3(self) -> Decimal:
        return sum((self.amount(c) for c in ("tva_consumption", "tva_redevance", "rtt", "surtaxe")), Decimal("0.000"))

    @property
    def total(self) -> Decimal:
        """Net payable: Total 1 + Total 2 + Total 3."""
        return self.total_1 + self.total_2 + self.total_3

    @property
    def depassement_alert(self) -> Optional[bool]:
        """True when the maximum S exceeds the subscribed power. No amount is computed."""
        return None if self.exceedance_kva is None else self.exceedance_kva > 0

    def amount(self, code: str) -> Decimal:
        return sum((line.amount for line in self.lines if line.code == code), Decimal("0.000"))

    def by_code(self) -> Dict[str, Decimal]:
        out: Dict[str, Decimal] = {}
        for line in self.lines:
            out[line.code] = out.get(line.code, Decimal("0.000")) + line.amount
        return out


def cos_phi(kwh, kvarh) -> Decimal:
    """cos phi = E_a / sqrt(E_a^2 + E_r^2) from monthly energies. Sign of E_r is ignored (leading and
    lagging are not distinguished). Zero energy gives 1."""
    ea, er = float(kwh), float(kvarh)
    s = math.hypot(ea, er)
    return Decimal(1) if s == 0 else Decimal(repr(abs(ea) / s))


def pf_steps(cos: Decimal, rule: PowerFactorRule) -> Tuple[Decimal, int]:
    """Return (cos phi as read for billing, signed steps from the reference). Partial steps do not count."""
    cos = min(dec(cos), Decimal(1))
    quantum = Decimal(1).scaleb(-rule.cos_phi_decimals)
    cos = cos.quantize(quantum, rounding=ROUND_FLOOR if rule.cos_phi_rounding == "floor" else ROUND_HALF_UP)
    steps = int(((cos - rule.reference) / rule.step).to_integral_value(rounding=ROUND_DOWN))
    if rule.max_steps is not None:
        steps = max(-rule.max_steps, min(rule.max_steps, steps))
    return cos, steps


def compute_bill(
    kwh=None,
    kvarh=None,
    max_s_kva=None,
    subscribed_kva=None,
    *,
    cos_phi_value=None,
    mode: str = "uniform",
    period_kwh: Optional[Dict[str, float]] = None,
    tariff: Optional[Tariff] = None,
) -> Bill:
    """Bill one month.

    Net = Total 1 + Total 2 + Total 3 (see module docstring). Uniform mode needs kwh. Time-of-use mode needs period_kwh ({period: kWh}); kwh is then their sum.
    Power factor comes from cos_phi_value if given (e.g. the printed 0.94), else from kwh and kvarh.
    """
    tariff = tariff or load_tariff()
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}, got {mode!r}")
    subscribed = dec(subscribed_kva) if subscribed_kva is not None else tariff.subscribed_power_kva

    if mode == "uniform":
        if kwh is None:
            raise ValueError("uniform mode needs kwh")
        total_kwh = dec(kwh)
        energy_lines = [
            Line("energy", "Energy", total_kwh, "kWh", tariff.energy_mill_per_kwh,
                 mill_to_tnd(total_kwh * tariff.energy_mill_per_kwh))
        ]
    else:
        if not period_kwh:
            raise ValueError("time_of_use mode needs period_kwh")
        rates = tariff.time_of_use.require_rates()
        unknown = set(period_kwh) - set(rates)
        if unknown:
            raise ValueError(f"unknown periods {sorted(unknown)}; configured: {sorted(rates)}")
        energy_lines = [
            Line(f"energy_{p}", f"Energy ({p})", dec(q), "kWh", rates[p], mill_to_tnd(dec(q) * rates[p]))
            for p, q in period_kwh.items()
        ]
        total_kwh = sum((dec(q) for q in period_kwh.values()), Decimal(0))
        if kwh is not None and abs(dec(kwh) - total_kwh) > Decimal("0.001"):
            raise ValueError("kwh does not equal the sum of period_kwh")

    if cos_phi_value is not None:
        raw_cos = dec(cos_phi_value)
    elif kvarh is not None:
        raw_cos = cos_phi(total_kwh, kvarh)
    else:
        raise ValueError("need cos_phi_value or kvarh for the power-factor line")
    cos, steps = pf_steps(raw_cos, tariff.power_factor)

    energy_amount = sum((line.amount for line in energy_lines), Decimal("0.000"))
    pct = -steps * tariff.power_factor.adjustment_pct_per_step  # bonus (steps>0) is negative
    pf_line = Line(
        "pf_adjustment", "Power-factor bonus/penalty", pct, "% of energy", energy_amount,
        money(energy_amount * pct / Decimal(100)),
    )
    total_1 = sum((line.amount for line in energy_lines), Decimal("0.000")) + pf_line.amount
    tva_1 = Line("tva_consumption", "TVA on consumption", total_1, "TND", tariff.tva_pct,
                 money(total_1 * tariff.tva_pct / Decimal(100)))
    premium = Line(
        "power_premium", "Power premium (subscribed)", subscribed, "kVA",
        tariff.power_premium_mill_per_kva_month, mill_to_tnd(subscribed * tariff.power_premium_mill_per_kva_month),
    )
    tva_2 = Line("tva_redevance", "TVA on power premium", premium.amount, "TND", tariff.tva_pct,
                 money(premium.amount * tariff.tva_pct / Decimal(100)))
    rtt = Line("rtt", "RTT contribution", Decimal(1), "fixed", tariff.rtt_contribution_tnd, tariff.rtt_contribution_tnd)
    surtaxe = Line(
        "surtaxe", "Surtaxe", total_kwh, "kWh", tariff.surtaxe_mill_per_kwh,
        mill_to_tnd(total_kwh * tariff.surtaxe_mill_per_kwh),
    )
    max_s = None if max_s_kva is None else dec(max_s_kva)
    exceed = None if max_s is None else max(Decimal(0), max_s - subscribed)
    return Bill(mode, (*energy_lines, pf_line, tva_1, premium, tva_2, rtt, surtaxe), cos, steps, max_s, subscribed, exceed)


def classify_periods(timestamps_interval_start, tariff: Optional[Tariff] = None) -> list:
    """Time-of-use period name for each interval start (pandas DatetimeIndex or datetimes)."""
    tou = (tariff or load_tariff()).time_of_use
    out = []
    for ts in timestamps_interval_start:
        for rule in tou.rules:
            if rule.months is not None and ts.month not in rule.months:
                continue
            if rule.weekdays is not None and ts.weekday() not in rule.weekdays:
                continue
            if rule.start_hour <= ts.hour < rule.end_hour:
                out.append(rule.period)
                break
        else:
            out.append(tou.default_period)
    return out


def period_energy(timestamps_interval_start, kwh: Iterable[float], tariff: Optional[Tariff] = None) -> Dict[str, float]:
    tariff = tariff or load_tariff()
    totals = {p: 0.0 for p in tariff.time_of_use.periods}
    for period, e in zip(classify_periods(timestamps_interval_start, tariff), kwh):
        if period not in totals:
            raise TariffNotConfigured(f"rule yields period {period!r} absent from energy_mill_per_kwh")
        totals[period] += float(e)
    return totals
