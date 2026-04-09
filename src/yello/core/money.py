"""Decimal helpers. All prices and sizes flow through Decimal to avoid
float drift across fee / walk-book math."""

from __future__ import annotations

from decimal import ROUND_DOWN, ROUND_HALF_EVEN, Decimal, getcontext

# 28 digits of precision is plenty for crypto book math and penny-sized
# prediction contracts alike.
getcontext().prec = 28

ZERO = Decimal("0")
ONE = Decimal("1")


def D(value: float | int | str | Decimal) -> Decimal:
    """Construct a Decimal from any numeric type without float round-trip."""
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def quantize_down(value: Decimal, step: Decimal) -> Decimal:
    """Round `value` down to the nearest multiple of `step`."""
    if step <= ZERO:
        return value
    return (value / step).to_integral_value(rounding=ROUND_DOWN) * step


def round_half_even(value: Decimal, digits: int) -> Decimal:
    q = Decimal(10) ** -digits
    return value.quantize(q, rounding=ROUND_HALF_EVEN)
