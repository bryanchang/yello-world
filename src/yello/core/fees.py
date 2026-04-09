"""Venue fee models.

Most crypto venues use a flat percentage (bps) on notional. Kalshi uses a
per-contract formula that is not a simple bps value, so we keep a protocol
that lets each venue plug in its own function.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from yello.core.models import Side
from yello.core.money import D, ZERO


class FeeFn(Protocol):
    def __call__(
        self,
        *,
        price: Decimal,
        size: Decimal,
        side: Side,
    ) -> Decimal:
        """Return the absolute fee in quote currency for this fill."""


@dataclass(frozen=True, slots=True)
class FeeSchedule:
    taker_bps: Decimal
    maker_bps: Decimal
    # If provided, overrides the bps calculation (e.g. Kalshi per-contract).
    custom: FeeFn | None = None

    def fee(
        self,
        *,
        price: Decimal,
        size: Decimal,
        side: Side,
        is_taker: bool = True,
    ) -> Decimal:
        if self.custom is not None:
            return self.custom(price=price, size=size, side=side)
        bps = self.taker_bps if is_taker else self.maker_bps
        notional = price * size
        return (notional * bps) / D(10_000)


def kalshi_trading_fee(
    *,
    price: Decimal,
    size: Decimal,
    side: Side,  # noqa: ARG001  (kalshi fee is symmetric)
) -> Decimal:
    """Exact Kalshi per-contract trading fee.

    Kalshi charges: fee = ceil(0.07 * price * (1 - price) * contracts * 100)
    in cents, where `price` is the contract price in dollars (0..1) and
    `contracts` is the number of contracts. See
    https://kalshi.com/docs/trading-fees for the current formula. We encode
    exactly to avoid silently under-reporting fees.
    """
    if size <= ZERO:
        return ZERO
    # Clamp to valid range; outside [0, 1] the fee formula is meaningless.
    p = max(D("0"), min(D("1"), price))
    fee_cents = D(math.ceil(float(D("0.07") * p * (D("1") - p) * size * D("100"))))
    return fee_cents / D("100")


# Default constructors for each venue.
def binance_fees() -> FeeSchedule:
    return FeeSchedule(taker_bps=D("10"), maker_bps=D("10"))


def coinbase_fees(tier: str = "retail") -> FeeSchedule:
    """Coinbase Advanced tiers. Retail is a worst-case upper bound."""
    if tier == "advanced":
        return FeeSchedule(taker_bps=D("40"), maker_bps=D("0"))
    return FeeSchedule(taker_bps=D("60"), maker_bps=D("40"))


def polymarket_fees() -> FeeSchedule:
    # Polymarket CLOB does not charge explicit taker/maker fees today.
    return FeeSchedule(taker_bps=D("0"), maker_bps=D("0"))


def kalshi_fees() -> FeeSchedule:
    return FeeSchedule(
        taker_bps=D("0"),
        maker_bps=D("0"),
        custom=kalshi_trading_fee,
    )
