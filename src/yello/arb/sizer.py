"""Clamp arbitrage opportunity size to respect risk caps."""

from __future__ import annotations

from decimal import Decimal

from yello.core.money import D, ZERO


def cap_by_notional(
    *, size: Decimal, reference_price: Decimal, max_notional: Decimal
) -> Decimal:
    """Clamp `size` so that `size * reference_price <= max_notional`."""
    if reference_price <= ZERO or max_notional <= ZERO:
        return ZERO
    max_by_notional = max_notional / reference_price
    return min(size, max_by_notional)


def cap_by_min_notional(
    *, size: Decimal, reference_price: Decimal, min_notional: Decimal
) -> Decimal:
    """Return ZERO if the size is below the venue's minimum notional."""
    if size * reference_price < min_notional:
        return ZERO
    return size


def floor_to_step(value: Decimal, step: Decimal) -> Decimal:
    if step <= ZERO:
        return value
    return (value // step) * step


def round_lot(size: Decimal, step: Decimal = D("0.00000001")) -> Decimal:
    """Floor `size` to the smallest tradeable step, default 8 decimals."""
    return floor_to_step(size, step)
