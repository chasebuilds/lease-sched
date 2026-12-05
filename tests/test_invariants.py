"""Properties that must hold for every lease, checked on synthetic and random registers."""

import random
from decimal import Decimal

import pytest
from helpers import asc, ifrs

from lease_sched.cashflows import monthly_rate, present_value, remaining
from lease_sched.engine import run_all, run_lease
from lease_sched.evalcheck import random_lease
from lease_sched.journal import journal, trial_balance
from lease_sched.model import Settings, parse_period, period_label
from lease_sched.money import ZERO, q2
from lease_sched.reports import disclosures, maturity, rollforward
from lease_sched.synth import generate_leases


def _random_leases(n=120, seed=11):
    rng = random.Random(seed)
    out = []
    for i in range(n):
        lease = random_lease(rng, i)
        try:
            run_lease(lease, asc())
        except ValueError:
            continue
        out.append(lease)
    return out


LEASES = _random_leases()


def _extras(lease):
    return lease.prepaid_rent + lease.idc - lease.incentives


@pytest.mark.parametrize("settings", [asc(), ifrs(ifrs_low_value_threshold=None, ifrs_short_term_exemption=False)], ids=["asc842", "ifrs16"])
def test_balances_run_off_to_zero(settings):
    for lease in LEASES:
        res = run_lease(lease, settings)
        assert res.rows[-1]["liab_close"] == 0
        assert res.rows[-1]["rou_close"] == 0
        assert len(res.rows) == lease.term_months


def test_operating_total_cost_equals_payments_net_of_incentives_plus_idc():
    for lease in LEASES:
        if lease.classification != "operating":
            continue
        res = run_lease(lease, asc())
        total_cost = sum(r["operating_cost"] for r in res.rows)
        assert total_cost == sum(res.flows.values(), ZERO) + _extras(lease)


def test_ifrs_and_asc_total_expense_equal_over_life():
    for lease in LEASES:
        a = run_lease(lease, asc())
        i = run_lease(lease, ifrs(ifrs_low_value_threshold=None, ifrs_short_term_exemption=False))
        assert i.model == "finance"
        assert a.total_expense() == i.total_expense() == sum(a.flows.values(), ZERO) + _extras(lease)


def test_rows_tie_every_month():
    for lease in LEASES[:40]:
        res = run_lease(lease, asc())
        prev_l = prev_r = ZERO
        for r in res.rows:
            assert r["liab_open"] == prev_l and r["rou_open"] == prev_r
            assert r["liab_close"] == r["liab_open"] + r["liab_addition"] + r["interest"] - r["payment"]
            assert r["rou_close"] == r["rou_open"] + r["rou_addition"] - r["rou_reduction"]
            prev_l, prev_r = r["liab_close"], r["rou_close"]


def test_liability_is_pv_of_remaining_payments_each_month():
    for lease in LEASES[:40]:
        res = run_lease(lease, asc())
        r = monthly_rate(lease.discount_rate_pct)
        for row in res.rows:
            pv = present_value(remaining(res.flows, row["month"], lease.advance), r, row["month"])
            assert abs(row["liab_close"] - q2(pv)) <= Decimal("0.01")


def _synthetic():
    import tomllib

    from lease_sched.model import settings_from_dict
    from lease_sched.synth import settings_toml

    leases = generate_leases(30, seed=3)
    return leases, settings_from_dict(tomllib.loads(settings_toml(leases)))


def test_journal_entries_balance_every_entry_and_month():
    leases, settings = _synthetic()
    results = run_all(leases, settings)
    lines = journal(results, settings)
    by_je = {}
    for line in lines:
        by_je.setdefault(line["je_id"], ZERO)
        by_je[line["je_id"]] += line["debit"] - line["credit"]
        assert (line["debit"] == 0) != (line["credit"] == 0)
    assert all(v == 0 for v in by_je.values())
    one = journal(results, settings, period="2026-03")
    assert one and sum(x["debit"] for x in one) == sum(x["credit"] for x in one)


def test_trial_balance_ties_to_schedules():
    leases, settings = _synthetic()
    results = run_all(leases, settings)
    end = "2030-12"
    tb = trial_balance(journal(results, settings, through=end))
    p = parse_period(end)
    liab = sum(r.balances_at(p)[0] for r in results)
    rou = sum(r.balances_at(p)[1] for r in results)
    assert -tb.get(settings.accounts["lease_liability"], ZERO) == liab
    assert tb.get(settings.accounts["rou_asset"], ZERO) == rou


@pytest.mark.parametrize("period", ["2024-06", "2025-12", "2026-12", "2028-03"])
def test_maturity_reconciles_to_liability(period):
    leases, settings = _synthetic()
    results = run_all(leases, settings)
    mat = maturity(results, period)
    p = parse_period(period)
    for model, table in mat.items():
        buckets = sum(table[k] for k in ("year_1", "year_2", "year_3", "year_4", "year_5", "thereafter"))
        assert buckets == table["total_undiscounted"]
        assert table["total_undiscounted"] - table["imputed_interest"] == table["lease_liability"]
        expected = sum(r.balances_at(p)[0] for r in results if r.model == model)
        assert table["lease_liability"] == expected
        assert table["imputed_interest"] >= 0
    # Independent check: liability equals PV of the remaining payments (within a cent per lease)
    for res in results:
        if res.model == "exempt":
            continue
        flows, rate, _ = res.terms_at(p)
        m = p - res.start_index + 1
        if m < 1 or res.balances_at(p)[0] == 0:
            continue
        pv = present_value(remaining(flows, m, res.lease.advance), monthly_rate(rate), m)
        assert abs(res.balances_at(p)[0] - q2(pv)) <= Decimal("0.01")


def test_rollforward_foots_and_disclosures():
    leases, settings = _synthetic()
    results = run_all(leases, settings)
    rf = rollforward(results, "2026-01", "2026-12")
    assert rf
    d = disclosures(results, "2026-12")
    for model in ("operating", "finance"):
        assert d[model]["liability_current"] + d[model]["liability_noncurrent"] == d[model]["lease_liability"]
        if d[model]["lease_liability"]:
            assert d[model]["weighted_avg_remaining_term_years"] > 0
            assert Decimal("0") < d[model]["weighted_avg_discount_rate_pct"] < Decimal("20")
    assert period_label(parse_period("2026-12")) == "2026-12"


def test_short_term_election_keeps_lease_off_balance_sheet():
    leases, _ = _synthetic()
    short = next(x for x in leases if x.term_months <= 12)
    res = run_lease(short, Settings(asc_short_term_election=True))
    assert res.model == "exempt"
    assert all(r["liab_close"] == 0 and r["rou_close"] == 0 for r in res.rows)
    assert sum(r["exempt_cost"] for r in res.rows) == sum(res.flows.values(), ZERO) + _extras(short)
    assert res.rows[-1]["deferred_rent_close"] == 0
