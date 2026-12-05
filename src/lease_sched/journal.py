"""Monthly journal entries built from the schedule rows.

Each entry is a list of lines with a debit or a credit; every entry balances.
The ROU asset is carried net (amortization credits the asset account directly).
Dates: commencement and remeasurement entries use the event date, payments in
advance the first day of the month, everything else the last day of the month.
"""

from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal

from .engine import LeaseResult
from .model import Settings, parse_period
from .money import ZERO

JE_FIELDS = ["je_id", "date", "period", "lease_id", "entry_type", "account", "debit", "credit", "memo"]


def _period_dates(period: str) -> tuple[date, date]:
    y, m = int(period[:4]), int(period[5:7])
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


class _Entry:
    def __init__(self, je_id: str, when: date, period: str, lease_id: str, kind: str, memo: str):
        self.head = {"je_id": je_id, "date": when.isoformat(), "period": period, "lease_id": lease_id, "entry_type": kind, "memo": memo}
        self.lines: list[tuple[str, Decimal]] = []

    def add(self, account: str, amount: Decimal) -> None:
        """Positive amount = debit, negative = credit."""
        if amount != 0:
            self.lines.append((account, amount))

    def rows(self) -> list[dict]:
        total = sum((a for _, a in self.lines), ZERO)
        if total != 0:
            raise AssertionError(f"journal entry {self.head['je_id']} does not balance ({total})")
        return [{**self.head, "account": acct, "debit": a if a > 0 else ZERO, "credit": -a if a < 0 else ZERO} for acct, a in self.lines]


def entries_for(res: LeaseResult, settings: Settings, period: str | None = None) -> list[dict]:
    acc = settings.accounts
    lease = res.lease
    lid = lease.lease_id
    out: list[dict] = []
    for row in res.rows:
        if period is not None and row["period"] != period:
            continue
        first, last = _period_dates(row["period"])
        seq = 0

        def entry(kind: str, when: date, memo: str, _row=row) -> _Entry:
            nonlocal seq
            seq += 1
            return _Entry(f"{lid}-{_row['period']}-{seq:02d}", when, _row["period"], lid, kind, memo)

        entries: list[_Entry] = []
        if row["event"] == "commencement":
            e = entry("commencement", lease.commencement, f"Commencement of {lid} ({res.model})")
            if res.model == "exempt":
                e.add(acc["deferred_rent"], lease.prepaid_rent + lease.idc - lease.incentives)
            else:
                e.add(acc["rou_asset"], row["rou_addition"])
                e.add(acc["lease_liability"], -row["liab_addition"])
            e.add(acc["prepaid_rent"], -lease.prepaid_rent)
            e.add(acc["cash"], lease.incentives - lease.idc)
            entries.append(e)
        if row["event"] == "remeasurement":
            ev = next(x for x in res.events if x["type"] == "remeasurement" and x["month"] == row["month"] - 1)
            e = entry("remeasurement", date.fromisoformat(ev["date"]), f"Remeasurement of {lid} at {ev['new_rate_pct']}%")
            e.add(acc["rou_asset"], row["rou_remeasure"])
            e.add(acc["lease_liability"], -row["liab_remeasure"])
            e.add(acc["gain_loss"], -row["gain_loss"])
            entries.append(e)
        if row["event"] == "termination":
            ev = next(x for x in res.events if x["type"] == "termination")
            e = entry("termination", date.fromisoformat(ev["date"]), f"Early termination of {lid}")
            e.add(acc["lease_liability"], row["liab_derecognized"])
            e.add(acc["rou_asset"], -row["rou_derecognized"])
            e.add(acc["cash"], -ev["payment"])
            e.add(acc["gain_loss"], -row["gain_loss"])
            entries.append(e)
            out.extend(line for x in entries for line in x.rows())
            continue

        if res.model == "exempt":
            e = entry("lease cost", last, f"Straight-line lease cost, {lid}")
            e.add(acc["exempt_cost"], row["exempt_cost"])
            e.add(acc["cash"], -row["payment"])
            e.add(acc["deferred_rent"], row["payment"] - row["exempt_cost"])
            entries.append(e)
        else:
            if res.model == "finance":
                e = entry("accrual", last, f"Interest and ROU amortization, {lid}")
                e.add(acc["interest_expense"], row["interest_expense"])
                e.add(acc["lease_liability"], -row["interest"])
                e.add(acc["amortization_expense"], row["amortization_expense"])
                e.add(acc["rou_asset"], -row["rou_reduction"])
            else:
                e = entry("accrual", last, f"Straight-line operating lease cost, {lid}")
                e.add(acc["lease_cost"], row["operating_cost"])
                e.add(acc["lease_liability"], -row["interest"])
                e.add(acc["rou_asset"], -row["rou_reduction"])
            entries.append(e)
            if row["payment"]:
                e = entry("payment", first if lease.advance else last, f"Lease payment, {lid}")
                e.add(acc["lease_liability"], row["payment"])
                e.add(acc["cash"], -row["payment"])
                entries.append(e)
        out.extend(line for x in entries for line in x.rows())
    return out


def journal(results: list[LeaseResult], settings: Settings, period: str | None = None, through: str | None = None) -> list[dict]:
    if period is not None:
        parse_period(period)
    rows = [line for res in results for line in entries_for(res, settings, period)]
    if through is not None:
        limit = parse_period(through)
        rows = [r for r in rows if parse_period(r["period"]) <= limit]
    rows.sort(key=lambda r: (r["period"], r["lease_id"], r["je_id"]))
    return rows


def trial_balance(lines: list[dict]) -> dict[str, Decimal]:
    tb: dict[str, Decimal] = {}
    for line in lines:
        tb[line["account"]] = tb.get(line["account"], ZERO) + line["debit"] - line["credit"]
    return dict(sorted(tb.items()))
