"""Walk-the-book fill simulator.

Given an orderbook and a requested size, returns the VWAP and remaining
unfilled size if the book can't absorb the order.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from yello.core.models import Orderbook, Side
from yello.core.money import ZERO


@dataclass(frozen=True, slots=True)
class SimFill:
    filled_size: Decimal
    vwap: Decimal
    remaining: Decimal


def walk_book(
    *,
    book: Orderbook,
    side: Side,
    size: Decimal,
) -> SimFill:
    """Walk the appropriate side of `book` to fill `size`.

    - Side.BUY walks `asks` (we hit the ask).
    - Side.SELL walks `bids` (we hit the bid).
    """
    levels = book.asks if side is Side.BUY else book.bids
    remaining = size
    notional = ZERO
    filled = ZERO
    for lvl in levels:
        if remaining <= ZERO:
            break
        take = min(remaining, lvl.size)
        notional += lvl.price * take
        filled += take
        remaining -= take
    vwap = (notional / filled) if filled > ZERO else ZERO
    return SimFill(filled_size=filled, vwap=vwap, remaining=remaining)
