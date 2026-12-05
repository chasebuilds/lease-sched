"""Money helpers.

All amounts are ``decimal.Decimal``. Cash amounts (payments, balances shown in
schedules, journal lines) are rounded to cents with ROUND_HALF_UP. Internal
present values are carried at full Decimal precision (28 significant digits,
the default context) and rounded only when a balance is reported.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENT = Decimal("0.01")
ZERO = Decimal("0")
ONE = Decimal("1")


def D(value: object) -> Decimal:
    """Parse a number into Decimal. Accepts '1,250.00', '$900', '', None."""
    if isinstance(value, Decimal):
        return value
    if value is None:
        return ZERO
    if isinstance(value, bool):
        raise ValueError(f"not a number: {value!r}")
    if isinstance(value, float):
        return Decimal(repr(value))
    if isinstance(value, int):
        return Decimal(value)
    text = str(value).strip().replace(",", "").replace("$", "").replace("%", "")
    if text == "":
        return ZERO
    try:
        result = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"not a number: {value!r}") from exc
    if not result.is_finite():
        raise ValueError(f"not a finite number: {value!r}")
    return result


def q2(value: Decimal) -> Decimal:
    """Round to cents, half up."""
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def cumulative_share(total: Decimal, step: int, steps: int) -> Decimal:
    """Cents allocated to period ``step`` (1-based) when ``total`` is spread evenly.

    Uses cumulative rounding: round(total * j / n) - round(total * (j - 1) / n).
    The running sum never drifts more than half a cent from the exact straight
    line, and the last period lands exactly on ``total``.
    """
    return q2(total * step / steps) - q2(total * (step - 1) / steps)
