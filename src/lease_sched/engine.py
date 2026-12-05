"""Schedule engine: one monthly row per lease month.

Liability (effective interest): the balance is carried unrounded month to
month, L <- (L - payment_in_advance) * (1 + r) - payment_in_arrears. The
reported closing balance is that value rounded to cents, and the reported
interest is the difference that makes the row tie:
interest = close - open + payments. The final month closes at exactly zero.

ROU asset:
- finance model: straight-line amortization over the remaining term of the
  current segment (from commencement, or from the last remeasurement).
- operating (ASC 842): one straight-line lease cost per month; the ROU asset
  reduction is the plug, straight-line cost minus liability accretion.
- exempt (short-term or low-value): no asset or liability; straight-line
  expense with a deferred rent balance that clears by the end.

Straight-line amounts use cumulative rounding (see money.cumulative_share), so
the totals land exactly on the cent.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from .cashflows import Flows, build_flows, escalated, is_unpaid, monthly_rate, period_start, present_value, remaining
from .classify import Classification, classify
from .model import Lease, Modification, Settings, month_index, period_label
from .money import ZERO, cumulative_share, q2

ROW_FIELDS = [
    "lease_id",
    "month",
    "period",
    "event",
    "liab_open",
    "liab_addition",
    "liab_remeasure",
    "payment",
    "interest",
    "liab_derecognized",
    "liab_close",
    "rou_open",
    "rou_addition",
    "rou_remeasure",
    "rou_reduction",
    "rou_derecognized",
    "rou_close",
    "interest_expense",
    "amortization_expense",
    "operating_cost",
    "exempt_cost",
    "deferred_rent_close",
    "gain_loss",
]
MONEY_FIELDS = [f for f in ROW_FIELDS if f not in ("lease_id", "month", "period", "event")]


@dataclass
class LeaseResult:
    lease: Lease
    cls: Classification
    initial_liability: Decimal
    initial_rou: Decimal
    flows: Flows  # all payments, after any modification
    rate_pct: Decimal  # current discount rate
    term_months: int  # current term
    rows: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    terminated_at: int | None = None
    # (k, flows, rate_pct, term): terms in force for balances at the end of month m > k
    versions: list[tuple[int, Flows, Decimal, int]] = field(default_factory=list)

    @property
    def model(self) -> str:
        return self.cls.model

    @property
    def start_index(self) -> int:
        return month_index(self.lease.commencement)

    def row_for(self, period_idx: int) -> dict | None:
        m = period_idx - self.start_index + 1
        return self.rows[m - 1] if 1 <= m <= len(self.rows) else None

    def balances_at(self, period_idx: int) -> tuple[Decimal, Decimal]:
        """(liability, ROU) at the end of the given calendar month."""
        if period_idx < self.start_index:
            return ZERO, ZERO
        row = self.row_for(period_idx)
        if row is None:
            return ZERO, ZERO
        return row["liab_close"], row["rou_close"]

    def terms_at(self, period_idx: int) -> tuple[Flows, Decimal, int]:
        m = period_idx - self.start_index + 1
        current = self.versions[0] if self.versions else (0, self.flows, self.rate_pct, self.term_months)
        for version in self.versions:
            if version[0] < m:
                current = version
        return current[1], current[2], current[3]

    def total_expense(self) -> Decimal:
        return sum(
            (r["interest_expense"] + r["amortization_expense"] + r["operating_cost"] + r["exempt_cost"] - r["gain_loss"] for r in self.rows),
            ZERO,
        )


def _new_row(lease: Lease, m: int) -> dict:
    row = {f: ZERO for f in MONEY_FIELDS}
    row.update(lease_id=lease.lease_id, month=m, period=period_label(month_index(lease.commencement) + m - 1), event="")
    return row


def _mod_month(lease: Lease, mod: Modification) -> int:
    return month_index(mod.effective) - month_index(lease.commencement)


def run_lease(lease: Lease, settings: Settings, mods: list[Modification] | None = None) -> LeaseResult:
    mods = sorted(mods or [], key=lambda x: x.effective)
    cls = classify(lease, settings)
    if cls.model == "exempt":
        if mods:
            raise ValueError(f"{lease.lease_id}: modifications are not supported on exempt (short-term/low-value) leases")
        return _run_exempt(lease, cls)

    flows = build_flows(lease)
    rate_pct = lease.discount_rate_pct
    r = monthly_rate(rate_pct)
    adv = lease.advance
    n = lease.term_months
    exact = present_value(flows, r)
    L0 = q2(exact)
    rou0 = L0 + lease.idc + lease.prepaid_rent - lease.incentives
    if rou0 < 0:
        raise ValueError(f"{lease.lease_id}: incentives exceed liability + IDC + prepaid; ROU asset would be negative")
    res = LeaseResult(lease, cls, L0, rou0, flows, rate_pct, n)
    res.versions.append((0, flows, rate_pct, n))
    finance = cls.model == "finance"

    by_month: dict[int, Modification] = {}
    for mod in mods:
        k = _mod_month(lease, mod)
        if not 1 <= k < n or k in by_month:
            raise ValueError(f"{lease.lease_id}: modification on {mod.effective} must fall inside the term, one per month")
        by_month[k] = mod

    liab = rou = ZERO
    seg_start, seg_len, seg_rou = 0, n, rou0
    seg_cost = rou0 - L0 + sum(flows.values(), ZERO)  # operating: remaining straight-line cost
    m = 1
    while m <= n:
        row = _new_row(lease, m)
        row["liab_open"], row["rou_open"] = liab, rou
        k = m - 1
        if m == 1:
            row["liab_addition"], row["rou_addition"], row["event"] = L0, rou0, "commencement"
            liab, rou = L0, rou0
            res.events.append({"type": "commencement", "month": 1, "liability": L0, "rou": rou0})
        mod = by_month.get(k)
        if mod and mod.kind == "terminate":
            gain = liab - rou - mod.termination_payment
            row.update(
                event="termination",
                liab_derecognized=liab,
                rou_derecognized=rou,
                gain_loss=gain,
                liab_close=ZERO,
                rou_close=ZERO,
            )
            res.rows.append(row)
            res.terminated_at = k
            res.term_months = k
            res.flows = {t: a for t, a in flows.items() if not is_unpaid(t, k, adv)}
            res.versions.append((k, res.flows, rate_pct, k))
            res.events.append(
                {"type": "termination", "month": k, "date": mod.effective.isoformat(), "payment": mod.termination_payment, "gain_loss": gain}
            )
            return res
        if mod:
            new_n = n + mod.extend_months
            if new_n <= k or new_n % lease.freq_months:
                raise ValueError(f"{lease.lease_id}: new term must extend past the modification and fit the payment frequency")
            rem = remaining(build_flows(lease, new_n), k, adv)
            if mod.new_payment is not None:
                rem = {t: escalated(mod.new_payment, lease.escalation_pct, max(0, period_start(t, lease) - k) // 12) for t in rem}
            flows = {t: a for t, a in flows.items() if not is_unpaid(t, k, adv)} | rem
            if mod.new_rate_pct is not None:
                rate_pct = mod.new_rate_pct
                r = monthly_rate(rate_pct)
            exact = present_value(rem, r, k)
            new_liab = q2(exact)
            d_liab = new_liab - liab
            new_rou = rou + d_liab
            gain = ZERO
            if new_rou < 0:  # liability fell by more than the asset carries
                gain, new_rou = -new_rou, ZERO
            row.update(event="remeasurement", liab_remeasure=d_liab, rou_remeasure=new_rou - rou)
            row["gain_loss"] += gain
            res.events.append(
                {
                    "type": "remeasurement",
                    "month": k,
                    "date": mod.effective.isoformat(),
                    "liability_change": d_liab,
                    "rou_change": new_rou - rou,
                    "gain_loss": gain,
                    "new_rate_pct": rate_pct,
                    "new_term_months": new_n,
                }
            )
            liab, rou, n = new_liab, new_rou, new_n
            res.versions.append((k, flows, rate_pct, n))
            seg_start, seg_len, seg_rou = k, n - k, rou
            seg_cost = rou - liab + sum(rem.values(), ZERO)

        pay_start = flows.get(k, ZERO) if adv else ZERO
        pay_end = ZERO if adv else flows.get(m, ZERO)
        exact = (exact - pay_start) * (1 + r) - pay_end
        close = ZERO if m == n else q2(exact)
        if m == n and abs(exact) >= Decimal("0.01"):
            raise AssertionError(f"{lease.lease_id}: liability did not run off ({exact})")
        interest = close - liab + pay_start + pay_end
        j = m - seg_start
        if finance:
            reduction = cumulative_share(seg_rou, j, seg_len)
            row["interest_expense"], row["amortization_expense"] = interest, reduction
        else:
            cost = cumulative_share(seg_cost, j, seg_len)
            reduction = cost - interest
            row["operating_cost"] = cost
        rou -= reduction
        row.update(payment=pay_start + pay_end, interest=interest, liab_close=close, rou_reduction=reduction, rou_close=rou)
        liab = close
        res.rows.append(row)
        m += 1

    if rou != 0:
        raise AssertionError(f"{lease.lease_id}: ROU asset did not run off ({rou})")
    res.flows, res.rate_pct, res.term_months = flows, rate_pct, n
    return res


def _run_exempt(lease: Lease, cls: Classification) -> LeaseResult:
    flows = build_flows(lease)
    n = lease.term_months
    opening = lease.prepaid_rent + lease.idc - lease.incentives
    total = sum(flows.values(), ZERO) + opening
    res = LeaseResult(lease, cls, ZERO, ZERO, flows, lease.discount_rate_pct, n)
    deferred = ZERO
    for m in range(1, n + 1):
        row = _new_row(lease, m)
        if m == 1:
            row["event"] = "commencement"
            deferred = opening
        pay = flows.get(m - 1, ZERO) if lease.advance else flows.get(m, ZERO)
        cost = cumulative_share(total, m, n)
        deferred += pay - cost
        row.update(payment=pay, exempt_cost=cost, deferred_rent_close=deferred)
        res.rows.append(row)
    if deferred != 0:
        raise AssertionError(f"{lease.lease_id}: deferred rent did not clear ({deferred})")
    return res


def run_all(leases: list[Lease], settings: Settings) -> list[LeaseResult]:
    ids = {lease.lease_id for lease in leases}
    for mod in settings.modifications:
        if mod.lease_id not in ids:
            raise ValueError(f"modification refers to unknown lease {mod.lease_id}")
    return [run_lease(lease, settings, [m for m in settings.modifications if m.lease_id == lease.lease_id]) for lease in leases]
