"""Small leases checked against arithmetic done independently with the annuity formula."""

from decimal import Decimal

from helpers import annuity_factor, asc, cents, make_lease

from lease_sched.engine import run_lease
from lease_sched.money import cumulative_share


def test_monthly_arrears_pv_and_first_month():
    # 12 payments of 1,000 at the end of each month, 12% a year compounded monthly.
    # r = 0.12 / 12 = 0.01
    # 1.01 ** 12 = 1.126825...; 1.01 ** -12 = 0.887449...
    # annuity factor = (1 - 0.887449) / 0.01 = 11.255077...
    # PV = 1,000 * 11.255077 = 11,255.08
    pv = 1000 * annuity_factor(0.01, 12)
    assert cents(pv) == Decimal("11255.08")
    res = run_lease(make_lease(), asc())
    assert res.initial_liability == Decimal("11255.08")
    first = res.rows[0]
    # Month 1: interest = 11,255.0775 * 0.01 = 112.55; close = 11,255.08 + 112.55 - 1,000 = 10,367.63
    assert first["interest"] == Decimal("112.55")
    assert first["liab_close"] == Decimal("10367.63")
    # Total interest over the life = payments - PV = 12,000 - 11,255.08 = 744.92
    assert sum(r["interest"] for r in res.rows) == Decimal("744.92")
    assert res.rows[-1]["liab_close"] == 0


def test_monthly_advance_pv():
    # Same lease paid at the start of each month: every payment is one month earlier,
    # so PV = arrears PV * 1.01 = 11,255.0775 * 1.01 = 11,367.63
    pv = 1000 * annuity_factor(0.01, 12) * 1.01
    assert cents(pv) == Decimal("11367.63")
    res = run_lease(make_lease(timing="advance"), asc())
    assert res.initial_liability == Decimal("11367.63")
    # Month 1: pay 1,000 at once; unrounded balance 10,367.6283 earns 103.6763 of interest.
    # Carried balance 10,471.3046 shows as 10,471.30, and the reported interest is the amount that
    # makes the row tie in cents: 10,471.30 - 11,367.63 + 1,000 = 103.67 (not round(103.6763) = 103.68).
    assert res.rows[0]["payment"] == Decimal("1000.00")
    assert res.rows[0]["liab_close"] == Decimal("10471.30")
    assert res.rows[0]["interest"] == Decimal("103.67")


def test_annual_payments_monthly_compounding():
    # 5 annual payments of 10,000 in arrears at 6% nominal, compounded monthly.
    # r = 0.005 a month; one year discount w = 1.005 ** -12 = 0.941905...
    # PV = 10,000 * (w + w^2 + ... + w^5) = 10,000 * w * (1 - w^5) / (1 - w) = about 41,932
    w = 1.005**-12
    pv = 10000 * w * (1 - w**5) / (1 - w)
    res = run_lease(make_lease(term_months=60, payment=Decimal("10000"), frequency="annual", discount_rate_pct=Decimal("6")), asc())
    assert res.initial_liability == cents(pv)
    # Effective annual rate is 1.005 ** 12 - 1 = 6.1678%, not 6%
    assert abs((1.005**12 - 1) - 0.061678) < 1e-6


def test_rou_initial_measurement():
    # ROU = liability + IDC + prepaid - incentives = 11,255.08 + 500 + 0 - 1,000 = 10,755.08
    res = run_lease(make_lease(idc=Decimal("500"), incentives=Decimal("1000")), asc())
    assert res.initial_rou == Decimal("10755.08")
    res2 = run_lease(make_lease(idc=Decimal("500"), prepaid_rent=Decimal("250"), incentives=Decimal("1000")), asc())
    assert res2.initial_rou == Decimal("11005.08")


def test_operating_straight_line_cost():
    # Total cost = payments 12,000 + IDC 500 - incentives 1,000 = 11,500; 11,500 / 12 = 958.333...
    # Cumulative rounding: month 1 = 958.33, month 2 = round(1,916.67) - 958.33 = 958.34, month 3 = 2,875.00 - 1,916.67 = 958.33
    res = run_lease(make_lease(classification="operating", idc=Decimal("500"), incentives=Decimal("1000")), asc())
    costs = [r["operating_cost"] for r in res.rows]
    assert costs[:3] == [Decimal("958.33"), Decimal("958.34"), Decimal("958.33")]
    assert sum(costs) == Decimal("11500.00")
    # ROU reduction in month 1 = cost - interest = 958.33 - 112.55 = 845.78; ROU = 10,755.08 - 845.78 = 9,909.30
    assert res.rows[0]["rou_reduction"] == Decimal("845.78")
    assert res.rows[0]["rou_close"] == Decimal("9909.30")


def test_finance_amortization_straight_line():
    # ROU 11,255.08 / 12 = 937.9233 -> 937.92, 937.93 (cumulative rounding), totals 11,255.08
    res = run_lease(make_lease(), asc())
    am = [r["amortization_expense"] for r in res.rows]
    assert am[0] == Decimal("937.92")
    assert sum(am) == Decimal("11255.08")
    assert res.rows[-1]["rou_close"] == 0


def test_escalation_and_free_rent():
    # 24 months, 2,000 a month in arrears, 3% annual step-up, 2 months free.
    # Payments: months 1-2 = 0, months 3-12 = 2,000, months 13-24 = 2,060.
    res = run_lease(
        make_lease(term_months=24, payment=Decimal("2000"), escalation_pct=Decimal("3"), free_rent_months=2, discount_rate_pct=Decimal("6")),
        asc(),
    )
    pays = [r["payment"] for r in res.rows]
    assert pays[:3] == [0, 0, Decimal("2000.00")]
    assert pays[12] == Decimal("2060.00")
    # PV = 2,000 * (a(24) - a(2)) + 60 * (a(24) - a(12)), a(n) = annuity factor at 0.5%
    a = lambda n: annuity_factor(0.005, n)  # noqa: E731
    pv = 2000 * (a(24) - a(2)) + 60 * (a(24) - a(12))
    assert res.initial_liability == cents(pv)


def test_zero_rate():
    res = run_lease(make_lease(discount_rate_pct=Decimal("0")), asc())
    assert res.initial_liability == Decimal("12000.00")
    assert all(r["interest"] == 0 for r in res.rows)


def test_cumulative_share_lands_on_total():
    parts = [cumulative_share(Decimal("100.00"), j, 3) for j in range(1, 4)]
    assert parts == [Decimal("33.33"), Decimal("33.34"), Decimal("33.33")]
    assert sum(parts) == Decimal("100.00")
