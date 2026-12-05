"""Cross-check the schedule engine against an independent closed-form model.

There is no ground truth for a lease schedule, so this is a consistency check,
not an accuracy score. The closed-form side is written separately from the
engine: it works in binary floats, never walks the month-by-month recurrence,
and computes each balance directly as a sum of geometric series (one series
per escalation year). The only shared input is the contract itself; payment
amounts are rounded to cents the same way (half up) because that is the cash
the contract says is paid.

Compared on every month of every lease:
- liability at month end vs PV of the remaining payments,
- monthly interest vs the closed-form change in PV plus payments,
- ROU asset (finance: straight line; operating: identity ROU = L + (ROU0 - L0) + paid - cost * m / n),
- total expense over the life vs payments + prepaid + IDC - incentives.
"""

from __future__ import annotations

import math
import random
from dataclasses import replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from .engine import run_lease
from .model import FREQ_MONTHS, Lease, Settings

TOLERANCE = 0.01  # one cent


def random_lease(rng: random.Random, i: int) -> Lease:
    freq = rng.choice(list(FREQ_MONTHS))
    f = FREQ_MONTHS[freq]
    term = f * rng.randint(max(1, 12 // f), max(2, 180 // f))
    return Lease(
        lease_id=f"R-{i:04d}",
        commencement=date(2024, rng.randint(1, 12), 1),
        term_months=term,
        payment=Decimal(rng.randrange(5000, 2_500_000)) / 100,
        discount_rate_pct=Decimal(rng.choice((0, 1, 3, 4, 5, 6, 7, 8, 10, 12, 15))) + Decimal(rng.randrange(0, 100)) / 100,
        frequency=freq,
        timing=rng.choice(("advance", "arrears")),
        escalation_pct=Decimal(rng.choice((0, 0, 1.5, 2, 3, 4.25, 5))).quantize(Decimal("0.01")),
        free_rent_months=rng.choice((0, 0, 0, 1, 2, 3, 6)) if term > 6 else 0,
        idc=Decimal(rng.choice((0, 0, 500, 2500, 12000))),
        incentives=Decimal(rng.choice((0, 0, 0, 1000, 5000))),
        prepaid_rent=Decimal(rng.choice((0, 0, 750))),
        classification=rng.choice(("finance", "operating")),
    )


def _cash(amount: float) -> float:
    return float(Decimal(repr(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


class ClosedForm:
    """Float model of one lease, balances by geometric series."""

    def __init__(self, lease: Lease):
        self.f = FREQ_MONTHS[lease.frequency]
        self.n = lease.term_months
        self.adv = lease.advance
        self.r = float(lease.discount_rate_pct) / 1200.0
        self.v = 1.0 / (1.0 + self.r)
        self.blocks = []  # (amount, first_t, count) payments at first_t, first_t + f, ...
        free = lease.free_rent_months
        for y in range(math.ceil(self.n / 12)):
            lo = max(12 * y, free)
            first_s = -(-lo // self.f) * self.f
            last_s = min(12 * y + 12, self.n) - 1
            if first_s > last_s:
                continue
            count = (last_s - first_s) // self.f + 1
            amount = float((lease.payment * (1 + lease.escalation_pct / 100) ** y).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
            self.blocks.append((amount, first_s + (0 if self.adv else self.f), count))
        self.total_pay = sum(a * c for a, _, c in self.blocks)
        self.extra = float(lease.prepaid_rent + lease.idc - lease.incentives)

    def _geo(self, k: int) -> float:
        return float(k) if self.r == 0 else (1 - self.v ** (self.f * k)) / (1 - self.v**self.f)

    def liability(self, m: int) -> float:
        """PV at month m of payments still unpaid at the end of month m."""
        total = 0.0
        for amount, t0, count in self.blocks:
            first_ok = m if self.adv else m + 1  # smallest unpaid t
            skip = max(0, -(-(first_ok - t0) // self.f))
            if skip >= count:
                continue
            t_first = t0 + skip * self.f
            total += amount * self.v ** (t_first - m) * self._geo(count - skip)
        return total

    def paid_through(self, m: int) -> float:
        """Cash paid in months 1..m (advance: t <= m - 1, arrears: t <= m)."""
        last = m - 1 if self.adv else m
        total = 0.0
        for amount, t0, count in self.blocks:
            if last >= t0:
                total += amount * min(count, (last - t0) // self.f + 1)
        return total


def check_lease(lease: Lease, settings: Settings) -> dict[str, list[float]]:
    res = run_lease(lease, settings)
    cf = ClosedForm(lease)
    L0 = cf.liability(0)
    rou0 = L0 + cf.extra
    total_cost = cf.total_pay + cf.extra
    diffs: dict[str, list[float]] = {"initial_liability": [abs(float(res.initial_liability) - L0)], "liability": [], "interest": [], "rou": []}
    prev = L0
    for row in res.rows:
        m = row["month"]
        L = cf.liability(m)
        paid_m = cf.paid_through(m) - cf.paid_through(m - 1)
        diffs["liability"].append(abs(float(row["liab_close"]) - L))
        diffs["interest"].append(abs(float(row["interest"]) - (L - prev + paid_m)))
        # finance: straight line; operating: ROU - L = (ROU0 - L0) + cash paid - straight-line cost to date
        rou = rou0 * (1 - m / cf.n) if lease.classification == "finance" else L + (rou0 - L0) + cf.paid_through(m) - total_cost * m / cf.n
        diffs["rou"].append(abs(float(row["rou_close"]) - rou))
        prev = L
    diffs["total_expense"] = [abs(float(res.total_expense()) - total_cost)]
    return diffs


def run_eval(n: int = 500, seed: int = 2026) -> dict:
    rng = random.Random(seed)
    settings = Settings(asc_short_term_election=False)
    agg: dict[str, list[float]] = {}
    models = {"finance": 0, "operating": 0}
    for i in range(n):
        lease = random_lease(rng, i)
        if lease.incentives > 0 and rng.random() < 0.5:
            lease = replace(lease, incentives=Decimal(0))
        try:
            d = check_lease(lease, settings)
        except ValueError:  # incentives larger than the asset: skip, the engine refuses these
            continue
        models[lease.classification] += 1
        for k, v in d.items():
            agg.setdefault(k, []).extend(v)
    rows = []
    for k in ("initial_liability", "liability", "interest", "rou", "total_expense"):
        v = agg.get(k, [0.0])
        rows.append({"metric": k, "comparisons": len(v), "max_abs_diff": max(v), "mean_abs_diff": sum(v) / len(v), "within_1_cent": max(v) <= TOLERANCE + 1e-6})
    return {"leases": sum(models.values()), "by_model": models, "seed": seed, "tolerance": TOLERANCE, "rows": rows}


def format_table(report: dict) -> str:
    lines = [
        f"Leases checked: {report['leases']} (finance {report['by_model']['finance']}, operating {report['by_model']['operating']}), seed {report['seed']}",
        "",
        f"{'metric':<18}{'comparisons':>12}{'max abs diff':>15}{'mean abs diff':>16}  within 1 cent",
    ]
    for r in report["rows"]:
        lines.append(f"{r['metric']:<18}{r['comparisons']:>12}{r['max_abs_diff']:>15.6f}{r['mean_abs_diff']:>16.6f}  {'yes' if r['within_1_cent'] else 'NO'}")
    return "\n".join(lines)
