from datetime import date
from decimal import Decimal

from lease_sched.model import Lease, Settings


def make_lease(**kw) -> Lease:
    base = dict(
        lease_id="T-1",
        commencement=date(2026, 1, 1),
        term_months=12,
        payment=Decimal("1000"),
        discount_rate_pct=Decimal("12"),
        frequency="monthly",
        timing="arrears",
        classification="finance",
    )
    base.update(kw)
    lease = Lease(**base)
    lease.validate()
    return lease


def asc(**kw) -> Settings:
    return Settings(**kw)


def ifrs(**kw) -> Settings:
    return Settings(standard="ifrs16", **kw)


def annuity_factor(rate: float, n: int) -> float:
    """Present value of 1 per period for n periods in arrears: (1 - (1 + r) ** -n) / r."""
    return n if rate == 0 else (1 - (1 + rate) ** -n) / rate


def cents(x: float) -> Decimal:
    return Decimal(str(round(x + 1e-12, 2))).quantize(Decimal("0.01"))
