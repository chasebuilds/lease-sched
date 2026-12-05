"""Roll-forward, maturity analysis and disclosure figures."""

from __future__ import annotations

from decimal import Decimal

from .cashflows import is_unpaid
from .engine import LeaseResult
from .model import parse_period, period_label
from .money import ZERO, q2

RF_FIELDS = [
    "lease_id",
    "model",
    "liab_opening",
    "liab_additions",
    "liab_interest",
    "liab_payments",
    "liab_remeasurements",
    "liab_derecognized",
    "liab_closing",
    "rou_opening",
    "rou_additions",
    "rou_remeasurements",
    "rou_amortization",
    "rou_derecognized",
    "rou_closing",
]
BUCKETS = ["year_1", "year_2", "year_3", "year_4", "year_5", "thereafter"]


def rollforward(results: list[LeaseResult], start: str, end: str) -> list[dict]:
    """Per-lease movement from the start of ``start`` to the end of ``end`` (inclusive months)."""
    a, b = parse_period(start), parse_period(end)
    if a > b:
        raise ValueError("roll-forward start is after end")
    out = []
    for res in results:
        if res.model == "exempt":
            continue
        rows = [r for r in res.rows if a <= parse_period(r["period"]) <= b]
        if not rows:
            continue
        rec = {"lease_id": res.lease.lease_id, "model": res.model}
        rec["liab_opening"] = rows[0]["liab_open"]
        rec["rou_opening"] = rows[0]["rou_open"]
        for key, src in (
            ("liab_additions", "liab_addition"),
            ("liab_interest", "interest"),
            ("liab_payments", "payment"),
            ("liab_remeasurements", "liab_remeasure"),
            ("liab_derecognized", "liab_derecognized"),
            ("rou_additions", "rou_addition"),
            ("rou_remeasurements", "rou_remeasure"),
            ("rou_amortization", "rou_reduction"),
            ("rou_derecognized", "rou_derecognized"),
        ):
            rec[key] = sum((r[src] for r in rows), ZERO)
        rec["liab_closing"] = rows[-1]["liab_close"]
        rec["rou_closing"] = rows[-1]["rou_close"]
        check_l = (
            rec["liab_opening"]
            + rec["liab_additions"]
            + rec["liab_interest"]
            - rec["liab_payments"]
            + rec["liab_remeasurements"]
            - rec["liab_derecognized"]
        )
        check_r = rec["rou_opening"] + rec["rou_additions"] + rec["rou_remeasurements"] - rec["rou_amortization"] - rec["rou_derecognized"]
        if check_l != rec["liab_closing"] or check_r != rec["rou_closing"]:
            raise AssertionError(f"roll-forward does not foot for {rec['lease_id']}")
        out.append(rec)
    return out


def rollforward_total(rows: list[dict]) -> dict:
    total = {"lease_id": "TOTAL", "model": ""}
    for f in RF_FIELDS[2:]:
        total[f] = sum((r[f] for r in rows), ZERO)
    return total


def _elapsed(res: LeaseResult, period_idx: int) -> int:
    return period_idx - res.start_index + 1


def remaining_payments(res: LeaseResult, period_idx: int) -> dict[int, Decimal]:
    """Unpaid payments at the end of the period, keyed by months after period end."""
    m = _elapsed(res, period_idx)
    if m < 1 or res.model == "exempt":
        return {}
    flows, _, _ = res.terms_at(period_idx)
    return {t - m: a for t, a in flows.items() if is_unpaid(t, m, res.lease.advance) and a}


def _bucket(delta: int, advance: bool) -> int:
    """Index 0..5 for year 1..5 / thereafter. Arrears pay at the end of month t, advance at the start of month t + 1."""
    year = delta // 12 + 1 if advance else max(1, -(-delta // 12))
    return min(year, 6) - 1


def maturity(results: list[LeaseResult], period: str) -> dict[str, dict]:
    """Undiscounted payments by year after the period end, less imputed interest, equals the liability."""
    p = parse_period(period)
    out = {}
    for model in ("operating", "finance"):
        buckets = [ZERO] * 6
        liability = ZERO
        for res in results:
            if res.model != model:
                continue
            for delta, amount in remaining_payments(res, p).items():
                buckets[_bucket(delta, res.lease.advance)] += amount
            liability += res.balances_at(p)[0]
        total = sum(buckets, ZERO)
        table = dict(zip(BUCKETS, buckets, strict=True))
        table.update(total_undiscounted=total, imputed_interest=total - liability, lease_liability=liability)
        out[model] = table
    return out


def disclosures(results: list[LeaseResult], period: str) -> dict:
    p = parse_period(period)
    first = p - 11
    out: dict = {"period_end": period, "twelve_months_from": period_label(first)}
    for model in ("operating", "finance"):
        liab = rou = current = ZERO
        w_term = w_rate = ZERO
        count = 0
        for res in results:
            if res.model != model:
                continue
            L, R = res.balances_at(p)
            if L == 0 and R == 0:
                continue
            count += 1
            liab += L
            rou += R
            later, _ = res.balances_at(p + 12)
            current += L - later
            _, rate_pct, term = res.terms_at(p)
            w_term += L * Decimal(term - _elapsed(res, p)) / Decimal(12)
            w_rate += L * rate_pct
        out[model] = {
            "leases": count,
            "rou_asset": rou,
            "lease_liability": liab,
            "liability_current": current,
            "liability_noncurrent": liab - current,
            "weighted_avg_remaining_term_years": q2(w_term / liab) if liab else None,
            "weighted_avg_discount_rate_pct": q2(w_rate / liab) if liab else None,
        }
    cost = {k: ZERO for k in ("finance_amortization", "finance_interest", "operating_lease_cost", "exempt_lease_cost", "gain_loss")}
    cash = {"operating_payments": ZERO, "finance_payments": ZERO}
    for res in results:
        for r in res.rows:
            if first <= parse_period(r["period"]) <= p:
                cost["finance_amortization"] += r["amortization_expense"]
                cost["finance_interest"] += r["interest_expense"]
                cost["operating_lease_cost"] += r["operating_cost"]
                cost["exempt_lease_cost"] += r["exempt_cost"]
                cost["gain_loss"] += r["gain_loss"]
                if res.model in ("operating", "finance"):
                    cash[f"{res.model}_payments"] += r["payment"]
    cost["total_lease_cost"] = (
        cost["finance_amortization"] + cost["finance_interest"] + cost["operating_lease_cost"] + cost["exempt_lease_cost"] - cost["gain_loss"]
    )
    out["lease_cost_12m"] = cost
    out["cash_paid_12m"] = cash
    out["weighting_note"] = "Weighted averages use each lease's liability balance at period end as the weight."
    return out
