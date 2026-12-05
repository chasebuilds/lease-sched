"""ASC 842 classification helper and model selection.

The five tests are the ones commonly summarized for ASC 842 lessees (a lease is
a finance lease when any one is met). The 75% and 90% cut-offs are common
practice thresholds people use when applying the "major part" and
"substantially all" wording; they are settings here, not rules. The helper
does not apply the "commencement near the end of economic life" carve-out,
residual value guarantees, or variable payments. Judgment belongs to the
preparer; the ``classification`` column overrides the helper.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from .cashflows import build_flows, monthly_rate, present_value
from .model import Lease, Settings
from .money import q2


@dataclass
class Classification:
    model: str  # "finance", "operating" or "exempt"
    reason: str
    asc_class: str  # what the ASC 842 helper says (or the override)
    tests: dict[str, bool | None] = field(default_factory=dict)
    term_ratio: Decimal | None = None
    pv_ratio: Decimal | None = None


def asc842_tests(lease: Lease, settings: Settings) -> tuple[dict[str, bool | None], Decimal | None, Decimal | None]:
    term_ratio = pv_ratio = None
    term_test = pv_test = None
    if lease.economic_life_months:
        term_ratio = Decimal(lease.term_months) / Decimal(lease.economic_life_months)
        term_test = term_ratio >= settings.term_threshold
    if lease.fair_value:
        # Lease payments for this test: PV of scheduled payments, plus payments
        # made before commencement, less incentives received.
        pv = q2(present_value(build_flows(lease), monthly_rate(lease.discount_rate_pct)))
        pv_ratio = (pv + lease.prepaid_rent - lease.incentives) / lease.fair_value
        pv_test = pv_ratio >= settings.pv_threshold
    tests = {
        "transfer_of_ownership": lease.transfer_ownership,
        "purchase_option_reasonably_certain": lease.purchase_option_certain,
        "major_part_of_economic_life": term_test,
        "substantially_all_of_fair_value": pv_test,
        "specialized_asset": lease.specialized,
    }
    return tests, term_ratio, pv_ratio


def classify(lease: Lease, settings: Settings) -> Classification:
    tests, term_ratio, pv_ratio = asc842_tests(lease, settings)
    met = [k for k, v in tests.items() if v]
    if lease.classification in ("finance", "operating"):
        asc_class, why = lease.classification, "override in register"
    else:
        asc_class = "finance" if met else "operating"
        why = ("met: " + ", ".join(met)) if met else "no test met"
    short_term = lease.term_months <= 12 and not lease.purchase_option_certain

    if settings.standard == "ifrs16":
        if settings.ifrs_short_term_exemption and short_term:
            model, reason = "exempt", "IFRS 16 short-term exemption (12 months or less)"
        elif (
            settings.ifrs_low_value_threshold is not None
            and lease.fair_value is not None
            and lease.fair_value <= settings.ifrs_low_value_threshold
        ):
            model, reason = "exempt", f"IFRS 16 low-value exemption (asset value <= {settings.ifrs_low_value_threshold})"
        else:
            model, reason = "finance", "IFRS 16 single lessee model"
    elif settings.asc_short_term_election and short_term:
        model, reason = "exempt", "ASC 842 short-term election (12 months or less)"
    else:
        model, reason = asc_class, why
    return Classification(model, reason, asc_class, tests, term_ratio, pv_ratio)
