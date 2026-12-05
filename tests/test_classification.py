from decimal import Decimal

from helpers import asc, ifrs, make_lease

from lease_sched.classify import classify


def test_no_test_met_is_operating():
    c = classify(make_lease(classification="auto", term_months=36, economic_life_months=120, fair_value=Decimal("100000")), asc())
    assert c.model == "operating"
    assert c.tests["major_part_of_economic_life"] is False
    assert c.term_ratio == Decimal("0.3")


def test_term_threshold_is_configurable():
    lease = make_lease(classification="auto", term_months=36, economic_life_months=48)  # 75%
    assert classify(lease, asc()).model == "finance"
    assert classify(lease, asc(term_threshold=Decimal("0.80"))).model == "operating"


def test_pv_threshold():
    # PV of 12 x 1,000 at 1% = 11,255.08; fair value 12,000 -> ratio 0.938
    lease = make_lease(classification="auto", fair_value=Decimal("12000"))
    c = classify(lease, asc())
    assert c.model == "finance" and c.tests["substantially_all_of_fair_value"]
    assert round(c.pv_ratio, 3) == Decimal("0.938")
    assert classify(lease, asc(pv_threshold=Decimal("0.95"))).model == "operating"


def test_missing_inputs_are_unknown_not_false():
    c = classify(make_lease(classification="auto"), asc())
    assert c.tests["major_part_of_economic_life"] is None
    assert c.tests["substantially_all_of_fair_value"] is None


def test_bool_tests_and_override():
    assert classify(make_lease(classification="auto", transfer_ownership=True), asc()).model == "finance"
    assert classify(make_lease(classification="auto", specialized=True), asc()).model == "finance"
    assert classify(make_lease(classification="operating", transfer_ownership=True), asc()).model == "operating"


def test_ifrs_single_model_and_exemptions():
    long = make_lease(classification="operating", term_months=24)
    assert classify(long, ifrs()).model == "finance"
    assert classify(make_lease(term_months=12), ifrs()).model == "exempt"
    assert classify(make_lease(term_months=12), ifrs(ifrs_short_term_exemption=False)).model == "finance"
    low = make_lease(term_months=36, fair_value=Decimal("3000"))
    assert classify(low, ifrs()).model == "exempt"
    assert classify(low, ifrs(ifrs_low_value_threshold=None)).model == "finance"
    # purchase option reasonably certain blocks the short-term exemption
    assert classify(make_lease(term_months=12, purchase_option_certain=True), ifrs()).model == "finance"
