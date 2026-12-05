"""Remeasurement and early termination."""

from datetime import date
from decimal import Decimal

import pytest
from helpers import annuity_factor, asc, cents, make_lease

from lease_sched.engine import run_lease
from lease_sched.journal import entries_for
from lease_sched.model import Modification
from lease_sched.money import ZERO

BASE = dict(term_months=24)  # 24 x 1,000 in arrears at 12% from 2026-01-01


def mod(**kw):
    d = dict(lease_id="T-1", effective=date(2027, 1, 1), kind="modify", new_rate_pct=Decimal("6"))
    d.update(kw)
    return Modification(**d)


@pytest.mark.parametrize("model", ["finance", "operating"])
def test_extension_remeasures_at_new_rate(model):
    lease = make_lease(classification=model, **BASE)
    res = run_lease(lease, asc(), [mod(extend_months=12)])
    # Before: 12 payments left at 1% a month: 1,000 * a(12, 1%) = 11,255.08
    old = cents(1000 * annuity_factor(0.01, 12))
    assert res.rows[11]["liab_close"] == old
    # After: 24 payments left (12 original + 12 extension) at 0.5%: 1,000 * a(24, 0.5%) = 22,562.87
    new = cents(1000 * annuity_factor(0.005, 24))
    assert new == Decimal("22562.87")
    row = res.rows[12]
    assert row["event"] == "remeasurement"
    assert row["liab_remeasure"] == new - old
    # ROU moves by the same amount as the liability
    assert row["rou_remeasure"] == row["liab_remeasure"]
    assert len(res.rows) == 36
    assert res.rows[-1]["liab_close"] == 0 and res.rows[-1]["rou_close"] == 0
    # Over the life, expense = all cash paid (36 x 1,000) since the ROU moved with the liability
    assert res.total_expense() == Decimal("36000.00")


def test_payment_change():
    lease = make_lease(classification="operating", **BASE)
    res = run_lease(lease, asc(), [mod(new_payment=Decimal("800"), new_rate_pct=Decimal("12"))])
    # Same rate, payments drop to 800 for the last 12 months: new PV = 800 * a(12, 1%) = 9,004.06
    assert res.rows[12]["liab_remeasure"] == cents(800 * annuity_factor(0.01, 12)) - cents(1000 * annuity_factor(0.01, 12))
    assert [r["payment"] for r in res.rows[11:14]] == [Decimal("1000.00"), Decimal("800.00"), Decimal("800.00")]
    assert res.total_expense() == Decimal(12 * 1000 + 12 * 800)


def test_termination_gain_and_entries():
    lease = make_lease(**BASE)
    res = run_lease(lease, asc(), [mod(kind="terminate", termination_payment=Decimal("500"), new_rate_pct=None)])
    # ROU0 = PV of 24 x 1,000 at 1% = 21,243.39. After 12 months of straight-line amortization the
    # asset is 21,243.39 - round(21,243.39 * 12 / 24) = 21,243.39 - 10,621.70 = 10,621.69.
    rou0 = cents(1000 * annuity_factor(0.01, 24))
    assert res.initial_rou == rou0 == Decimal("21243.39")
    liab12 = cents(1000 * annuity_factor(0.01, 12))
    assert res.rows[11]["rou_close"] == Decimal("10621.69")
    # Gain = liability 11,255.08 - ROU 10,621.69 - cash 500 = 133.39
    last = res.rows[-1]
    assert last["event"] == "termination"
    assert last["gain_loss"] == liab12 - Decimal("10621.69") - Decimal("500") == Decimal("133.39")
    assert last["liab_close"] == 0 and last["rou_close"] == 0
    assert len(res.rows) == 13
    lines = entries_for(res, asc())
    assert sum(x["debit"] for x in lines) == sum(x["credit"] for x in lines)
    term = [x for x in lines if x["entry_type"] == "termination"]
    assert {x["account"] for x in term} >= {"7900 Gain or loss on lease changes", "1000 Cash"}
    # Life-to-date expense = 12 payments + termination cash (asset and liability both cleared)
    assert res.total_expense() == Decimal("12500.00")


def test_rou_floor_on_large_reduction():
    # Payment cut to zero with ROU already small: the liability drop exceeds the asset, excess is a gain
    lease = make_lease(classification="finance", idc=ZERO, **BASE)
    res = run_lease(lease, asc(), [mod(effective=date(2027, 10, 1), new_payment=Decimal("0"), new_rate_pct=Decimal("12"))])
    row = next(r for r in res.rows if r["event"] == "remeasurement")
    assert row["rou_open"] + row["rou_remeasure"] == 0
    assert row["gain_loss"] > 0
    assert row["liab_open"] + row["liab_remeasure"] == 0
    assert sum(x["debit"] - x["credit"] for x in entries_for(res, asc())) == 0


def test_invalid_modifications():
    lease = make_lease(**BASE)
    with pytest.raises(ValueError):
        run_lease(lease, asc(), [mod(effective=date(2030, 1, 1))])
    with pytest.raises(ValueError):
        run_lease(make_lease(term_months=12, classification="auto"), asc(asc_short_term_election=True), [mod(effective=date(2026, 6, 1))])
