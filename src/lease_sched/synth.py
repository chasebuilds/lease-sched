"""Synthetic lease register and settings. Made-up data only, no real names."""

from __future__ import annotations

import random
from datetime import date
from decimal import Decimal
from pathlib import Path

from .export import write_csv
from .model import REGISTER_COLUMNS, Lease, month_index, period_label

ASSETS = [
    # asset_class, descriptions, payment range, term choices, frequency, econ life months, fair value multiple of annual rent
    ("Office", ["Office suite 3B", "Office floor 2", "Satellite office", "Office suite 410"], (3500, 14000), (36, 60, 84, 120), "monthly", None, None),
    ("Warehouse", ["Distribution bay A", "Cold storage unit", "Overflow warehouse"], (6000, 22000), (60, 84, 120), "monthly", None, None),
    ("Vehicle", ["Delivery van 07", "Service truck 12", "Pool car 3", "Box truck 2"], (450, 1200), (36, 48, 60), "monthly", 96, 3.6),
    ("Equipment", ["Forklift 4", "Packaging line", "CNC router", "Floor scrubber"], (900, 5200), (36, 48, 60), "monthly", 84, 4.0),
    ("IT", ["Server rack lease", "Network switches", "Laptop fleet"], (1500, 9000), (24, 36), "quarterly", 48, 2.4),
    ("Copier", ["Copier 2F", "Copier lobby"], (90, 160), (36, 60), "monthly", 72, 3.0),
    ("Storage", ["Seasonal storage unit"], (700, 1400), (12,), "monthly", None, None),
]
RATES = [Decimal(x) for x in ("4.25", "5.00", "5.75", "6.25", "6.50", "7.00", "7.75", "8.50")]


def _money(rng: random.Random, lo: int, hi: int, step: int = 25) -> Decimal:
    return Decimal(rng.randrange(lo // step, hi // step + 1) * step)


def generate_leases(n: int = 24, seed: int = 7, start: date = date(2022, 1, 1), end: date = date(2026, 9, 1)) -> list[Lease]:
    rng = random.Random(seed)
    leases = []
    span = month_index(end) - month_index(start)
    for i in range(1, n + 1):
        cls, names, (lo, hi), terms, freq, life, fv_mult = ASSETS[rng.randrange(len(ASSETS))]
        term = rng.choice(terms)
        idx = month_index(start) + rng.randrange(span + 1)
        y, m = divmod(idx, 12)
        payment = _money(rng, lo, hi)
        real_estate = cls in ("Office", "Warehouse")
        annual = payment * (12 if freq == "monthly" else 4)
        fair_value = None
        if fv_mult is not None:
            fair_value = (annual * Decimal(str(fv_mult)) * Decimal(rng.choice(("0.8", "1.0", "1.4", "2.2")))).quantize(Decimal("1"))
        if cls == "Copier":
            fair_value = Decimal(rng.choice((3800, 4600)))
        leases.append(
            Lease(
                lease_id=f"L-{i:03d}",
                description=rng.choice(names),
                asset_class=cls,
                commencement=date(y, m + 1, 1),
                term_months=term,
                payment=payment,
                frequency=freq,
                timing="advance" if real_estate or rng.random() < 0.5 else "arrears",
                escalation_pct=Decimal(rng.choice(("2.5", "3.0", "3.5"))) if real_estate else Decimal(0),
                free_rent_months=rng.choice((0, 0, 2, 3)) if real_estate else 0,
                idc=_money(rng, 0, 6000, 250) if real_estate else Decimal(0),
                incentives=_money(rng, 0, 20000, 500) if real_estate and rng.random() < 0.5 else Decimal(0),
                prepaid_rent=payment if real_estate and rng.random() < 0.3 else Decimal(0),
                discount_rate_pct=rng.choice(RATES),
                classification="auto",
                transfer_ownership=cls == "Vehicle" and rng.random() < 0.25,
                purchase_option_certain=cls == "Equipment" and rng.random() < 0.2,
                specialized=False,
                economic_life_months=life,
                fair_value=fair_value,
            )
        )
    return leases


def lease_row(lease: Lease) -> dict:
    return {c: getattr(lease, c) for c in REGISTER_COLUMNS}


def settings_toml(leases: list[Lease], reporting_period: str = "2026-12", standard: str = "asc842") -> str:
    """Settings with two modifications and one early termination on long leases that are live at the reporting date."""
    rp = int(reporting_period[:4]) * 12 + int(reporting_period[5:]) - 1
    live = [x for x in leases if month_index(x.commencement) + 6 < rp < month_index(x.commencement) + x.term_months - 6]
    lines = [
        "# lease-sched settings (synthetic example)",
        "[general]",
        f'standard = "{standard}"          # "asc842" or "ifrs16"',
        f'reporting_period = "{reporting_period}"',
        'currency = "USD"',
        'entity = "Example Entity"',
        "",
        "[classification]",
        "# Common practice thresholds, not rules. Change them to your policy.",
        "term_threshold = 0.75   # lease term / remaining economic life",
        "pv_threshold = 0.90     # PV of lease payments / fair value",
        "",
        "[asc842]",
        "short_term_election = true",
        "",
        "[ifrs16]",
        "short_term_exemption = true",
        "low_value_threshold = 5000",
        "",
        "[accounts]",
        'rou_asset = "1610 Right-of-use asset"',
        'lease_liability = "2610 Lease liability"',
        'cash = "1000 Cash"',
        "",
    ]
    picks = sorted(live, key=lambda x: (-x.term_months, x.lease_id))[:3]
    for n, lease in enumerate(picks):
        start = month_index(lease.commencement)
        eff_idx = max(start + 1, rp - 8 + n * 2)
        eff = period_label(eff_idx) + "-01"
        lines.append("[[modifications]]")
        lines.append(f'lease_id = "{lease.lease_id}"')
        lines.append(f'effective = "{eff}"')
        if n == 0:
            lines += ['kind = "modify"', f"extend_months = {24 if lease.term_months % 12 == 0 else lease.freq_months * 8}", 'new_rate_pct = "7.25"']
        elif n == 1:
            lines += ['kind = "modify"', f'new_payment = "{(lease.payment * Decimal("0.9")).quantize(Decimal("1"))}"', 'new_rate_pct = "7.00"']
        else:
            lines += ['kind = "terminate"', f'termination_payment = "{(lease.payment * 3).quantize(Decimal("1"))}"']
        lines.append("")
    return "\n".join(lines)


def write_example(out_dir: str | Path, n: int = 24, seed: int = 7, reporting_period: str = "2026-12", standard: str = "asc842") -> tuple[Path, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    leases = generate_leases(n, seed)
    reg = write_csv(out / "register.csv", [lease_row(x) for x in leases], REGISTER_COLUMNS)
    settings = out / "settings.toml"
    settings.write_text(settings_toml(leases, reporting_period, standard), encoding="utf-8")
    return reg, settings
