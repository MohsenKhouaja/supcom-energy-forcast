"""Line-by-line reconciliation of the engine against the 09-2026 STEG invoice (values in configs/tariff.yaml)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Optional, Tuple

from .config import Tariff, load_tariff
from .engine import Bill, compute_bill


@dataclass(frozen=True)
class LineCheck:
    code: str
    invoice: Decimal
    engine: Decimal

    @property
    def matches(self) -> bool:
        return self.invoice == self.engine


@dataclass(frozen=True)
class GoldenResult:
    bill: Bill
    checks: Tuple[LineCheck, ...]  # every line, Total 1/2/3 and the net

    @property
    def reproduced(self) -> bool:
        return all(c.matches for c in self.checks)

    @property
    def mismatches(self) -> Tuple[LineCheck, ...]:
        return tuple(c for c in self.checks if not c.matches)


def reconcile_golden(tariff: Optional[Tariff] = None, from_kvarh: bool = False) -> GoldenResult:
    """Bill the 09-2026 inputs and compare every invoice line.

    from_kvarh=True derives cos phi from kWh and kvarh instead of using the printed 0.94."""
    tariff = tariff or load_tariff()
    g = tariff.golden_invoice
    i = g["inputs"]
    bill = compute_bill(
        kwh=i["kwh"],
        kvarh=i["kvarh"] if from_kvarh else None,
        cos_phi_value=None if from_kvarh else i["cos_phi"],
        subscribed_kva=i["subscribed_power_kva"],
        tariff=tariff,
    )
    checks = [LineCheck(code, Decimal(v), bill.amount(code)) for code, v in g["lines_tnd"].items()]
    checks += [LineCheck(name, Decimal(v), getattr(bill, name)) for name, v in g["totals_tnd"].items()]
    checks.append(LineCheck("net", Decimal(g["net_tnd"]), bill.total))
    return GoldenResult(bill, tuple(checks))
