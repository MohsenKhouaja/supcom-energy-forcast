"""Tariff configuration loader. configs/tariff.yaml is JSON syntax (valid YAML 1.2), so no YAML dependency."""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Dict, Optional, Tuple

DEFAULT_PATH = Path(__file__).resolve().parents[3] / "configs" / "tariff.yaml"


class TariffNotConfigured(ValueError):
    """Raised instead of billing with a rate that nobody supplied."""


@dataclass(frozen=True)
class PowerFactorRule:
    reference: Decimal
    step: Decimal
    adjustment_pct_per_step: Decimal
    cos_phi_decimals: int
    cos_phi_rounding: str  # "round" (half up) or "floor"
    max_steps: Optional[int]


@dataclass(frozen=True)
class TouRule:
    period: str
    start_hour: int
    end_hour: int
    months: Optional[Tuple[int, ...]]
    weekdays: Optional[Tuple[int, ...]]


@dataclass(frozen=True)
class TimeOfUse:
    status: str
    default_period: str
    rules: Tuple[TouRule, ...]
    energy_mill_per_kwh: Dict[str, Optional[Decimal]]

    @property
    def periods(self) -> Tuple[str, ...]:
        return tuple(self.energy_mill_per_kwh)

    def require_rates(self) -> Dict[str, Decimal]:
        missing = [p for p, r in self.energy_mill_per_kwh.items() if r is None]
        if missing:
            raise TariffNotConfigured(
                f"time_of_use energy_mill_per_kwh is null for {missing}; enter evidenced rates in "
                "configs/tariff.yaml before billing in time-of-use mode"
            )
        return dict(self.energy_mill_per_kwh)


@dataclass(frozen=True)
class Tariff:
    version: str
    subscribed_power_kva: Decimal
    energy_mill_per_kwh: Decimal
    power_premium_mill_per_kva_month: Decimal
    surtaxe_mill_per_kwh: Decimal
    tva_pct: Decimal
    rtt_contribution_tnd: Decimal
    power_factor: PowerFactorRule
    time_of_use: TimeOfUse
    golden_invoice: dict


def _dec(value) -> Optional[Decimal]:
    return None if value is None else Decimal(str(value))


def parse_tariff(raw: dict) -> Tariff:
    uni, pf, tou = raw["uniform"], raw["uniform"]["power_factor"], raw["time_of_use"]
    rules = tuple(
        TouRule(
            r["period"], int(r["start_hour"]), int(r["end_hour"]),
            tuple(r["months"]) if r.get("months") else None,
            tuple(r["weekdays"]) if r.get("weekdays") is not None else None,
        )
        for r in tou["rules"]
    )
    return Tariff(
        version=raw["version"],
        subscribed_power_kva=Decimal(raw["subscribed_power_kva"]),
        energy_mill_per_kwh=Decimal(uni["energy_mill_per_kwh"]),
        power_premium_mill_per_kva_month=Decimal(uni["power_premium_mill_per_kva_month"]),
        surtaxe_mill_per_kwh=Decimal(uni["surtaxe_mill_per_kwh"]),
        tva_pct=Decimal(uni["tva_pct"]),
        rtt_contribution_tnd=Decimal(uni["rtt_contribution_tnd"]),
        power_factor=PowerFactorRule(
            reference=Decimal(pf["reference"]),
            step=Decimal(pf["step"]),
            adjustment_pct_per_step=Decimal(pf["adjustment_pct_per_step"]),
            cos_phi_decimals=int(pf["cos_phi_decimals"]),
            cos_phi_rounding=pf["cos_phi_rounding"],
            max_steps=None if pf["max_steps"] is None else int(pf["max_steps"]),
        ),
        time_of_use=TimeOfUse(
            status=tou["status"],
            default_period=tou["default_period"],
            rules=rules,
            energy_mill_per_kwh={p: _dec(r) for p, r in tou["energy_mill_per_kwh"].items()},
        ),
        golden_invoice=raw["golden_invoice"],
    )


def load_tariff(path=None) -> Tariff:
    path = Path(path) if path else DEFAULT_PATH
    return parse_tariff(json.loads(path.read_text(encoding="utf-8")))
