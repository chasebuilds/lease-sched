"""Payment streams and present values.

Time is counted in whole months from commencement (t = 0). A payment period
that starts at month s and lasts f months is paid at t = s (advance) or
t = s + f (arrears).

Discounting convention: the annual discount rate is a nominal rate compounded
monthly. The monthly rate is r = annual / 12 and a payment at month t is
discounted by (1 + r) ** -t. A 6% annual rate therefore means 0.5% a month and
an effective annual rate of about 6.168%.

Escalation: the payment steps up by escalation_pct once every 12 months from
commencement, compounding (year y pays payment * (1 + e) ** y). The year is set
by the start month of the payment period.

Free rent: payment periods that start before ``free_rent_months`` pay nothing.
Each non-zero payment is rounded to cents, because it is a cash amount.
"""

from __future__ import annotations

from decimal import Decimal

from .model import Lease
from .money import ONE, ZERO, q2

Flows = dict[int, Decimal]


def monthly_rate(annual_pct: Decimal) -> Decimal:
    return annual_pct / Decimal(100) / Decimal(12)


def escalated(base: Decimal, escalation_pct: Decimal, years: int) -> Decimal:
    return q2(base * (ONE + escalation_pct / Decimal(100)) ** years)


def period_start(t: int, lease: Lease) -> int:
    return t if lease.advance else t - lease.freq_months


def build_flows(lease: Lease, term_months: int | None = None) -> Flows:
    """Scheduled payments keyed by month t, for the original (or extended) term."""
    term = lease.term_months if term_months is None else term_months
    f = lease.freq_months
    flows: Flows = {}
    for s in range(0, term, f):
        amount = ZERO if s < lease.free_rent_months else escalated(lease.payment, lease.escalation_pct, s // 12)
        flows[s if lease.advance else s + f] = amount
    return flows


def is_unpaid(t: int, k: int, advance: bool) -> bool:
    """True when a payment at month t is still owed at the end of month k."""
    return t >= k if advance else t > k


def remaining(flows: Flows, k: int, advance: bool) -> Flows:
    return {t: a for t, a in flows.items() if is_unpaid(t, k, advance)}


def present_value(flows: Flows, rate: Decimal, at: int = 0) -> Decimal:
    """Exact (unrounded) PV at month ``at`` of the given payments."""
    base = ONE + rate
    return sum((a / base ** (t - at) for t, a in flows.items()), ZERO)
