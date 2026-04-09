"""Cross-venue crypto arbitrage math.

Walks two live orderbooks simultaneously to find the maximum size that
can be traded profitably after fees. The algorithm:

  For each level of asks on venue A and bids on venue B (the 'buy low
  A, sell high B' direction), the incremental trade size is
  `min(remaining_ask_size, remaining_bid_size)`. The incremental gross
  edge is `(bid_B_price - ask_A_price) * incremental_size`. The
  incremental fees are `ask_A_price * incremental_size * fee_A_bps +
  bid_B_price * incremental_size * fee_B_bps`. We keep consuming
  levels while the incremental net edge is strictly positive.

This guarantees that every unit of size we claim is individually
profitable, and therefore the aggregate net edge is optimal for the
current snapshot.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from yello.core.fees import FeeSchedule
from yello.core.models import Orderbook, Side
from yello.core.money import D, ZERO


@dataclass(frozen=True, slots=True)
class CryptoEdge:
    """Result of walking two books in one direction."""

    total_size: Decimal         # base units, filled in this direction
    gross_pnl: Decimal          # quote, before fees
    fees: Decimal               # quote, total across both legs
    net_pnl: Decimal            # quote, after fees
    buy_vwap: Decimal           # quote/base on the BUY venue
    sell_vwap: Decimal          # quote/base on the SELL venue

    @property
    def per_unit_net_edge(self) -> Decimal:
        if self.total_size == ZERO:
            return ZERO
        return self.net_pnl / self.total_size


def walk_cross_books(
    *,
    buy_book: Orderbook,
    buy_fees: FeeSchedule,
    sell_book: Orderbook,
    sell_fees: FeeSchedule,
    max_size: Decimal | None = None,
) -> CryptoEdge:
    """Walk `buy_book.asks` and `sell_book.bids` level-by-level.

    We stop as soon as the next incremental trade would be loss-making
    (or when a size cap is hit, or the books are exhausted on either
    side).
    """
    total_size = ZERO
    gross_pnl = ZERO
    total_fees = ZERO
    buy_notional = ZERO
    sell_notional = ZERO

    asks = iter(buy_book.asks)
    bids = iter(sell_book.bids)
    cur_ask = next(asks, None)
    cur_bid = next(bids, None)
    ask_remain = cur_ask.size if cur_ask else ZERO
    bid_remain = cur_bid.size if cur_bid else ZERO

    while cur_ask is not None and cur_bid is not None:
        if cur_bid.price <= cur_ask.price:
            break  # books aren't crossed any further; no more gross edge

        incremental = min(ask_remain, bid_remain)
        if max_size is not None:
            remaining_cap = max_size - total_size
            if remaining_cap <= ZERO:
                break
            incremental = min(incremental, remaining_cap)

        if incremental <= ZERO:
            break

        gross_inc = (cur_bid.price - cur_ask.price) * incremental
        buy_notional_inc = cur_ask.price * incremental
        sell_notional_inc = cur_bid.price * incremental

        buy_fee_inc = buy_fees.fee(
            price=cur_ask.price, size=incremental, side=Side.BUY
        )
        sell_fee_inc = sell_fees.fee(
            price=cur_bid.price, size=incremental, side=Side.SELL
        )
        fees_inc = buy_fee_inc + sell_fee_inc
        net_inc = gross_inc - fees_inc

        if net_inc <= ZERO:
            break  # stop at the first loss-making increment

        total_size += incremental
        gross_pnl += gross_inc
        total_fees += fees_inc
        buy_notional += buy_notional_inc
        sell_notional += sell_notional_inc

        ask_remain -= incremental
        bid_remain -= incremental
        if ask_remain <= ZERO:
            cur_ask = next(asks, None)
            ask_remain = cur_ask.size if cur_ask else ZERO
        if bid_remain <= ZERO:
            cur_bid = next(bids, None)
            bid_remain = cur_bid.size if cur_bid else ZERO

    buy_vwap = (buy_notional / total_size) if total_size > ZERO else ZERO
    sell_vwap = (sell_notional / total_size) if total_size > ZERO else ZERO
    return CryptoEdge(
        total_size=total_size,
        gross_pnl=gross_pnl,
        fees=total_fees,
        net_pnl=gross_pnl - total_fees,
        buy_vwap=buy_vwap,
        sell_vwap=sell_vwap,
    )


def best_direction(
    *,
    book_a: Orderbook,
    fees_a: FeeSchedule,
    book_b: Orderbook,
    fees_b: FeeSchedule,
    max_size: Decimal | None = None,
) -> tuple[str, CryptoEdge] | None:
    """Try both directions (A->B and B->A) and return the profitable one,
    or None if neither has positive net edge. Returns `(buy_venue_name,
    CryptoEdge)`.
    """
    a_to_b = walk_cross_books(
        buy_book=book_a,
        buy_fees=fees_a,
        sell_book=book_b,
        sell_fees=fees_b,
        max_size=max_size,
    )
    b_to_a = walk_cross_books(
        buy_book=book_b,
        buy_fees=fees_b,
        sell_book=book_a,
        sell_fees=fees_a,
        max_size=max_size,
    )
    candidates: list[tuple[str, CryptoEdge]] = []
    if a_to_b.net_pnl > ZERO:
        candidates.append((book_a.venue, a_to_b))
    if b_to_a.net_pnl > ZERO:
        candidates.append((book_b.venue, b_to_a))
    if not candidates:
        return None
    return max(candidates, key=lambda kv: kv[1].net_pnl)


def apply_latency_haircut(
    book: Orderbook,
    *,
    book_latency_ms: int,
    walk_fraction_cap: Decimal = D("0.25"),
) -> Orderbook:
    """Conservatively discount the top of the book to model latency.

    Assumes the top-of-book depth we *see* is partially stale:
      - Drop the first `book_latency_ms / 1000` seconds' worth of depth
        (crude proxy: remove a fixed fraction of the top level's size).
      - Cap any single level's usable size at `walk_fraction_cap` of the
        cumulative depth of the top 5 levels.

    This is intentionally coarse — the goal is not a perfect model but
    to keep the PnL honest when the book is thin.
    """
    if not book.bids and not book.asks:
        return book

    # Cumulative depth in the top 5 levels on each side.
    top_bid_depth = sum((lv.size for lv in book.bids[:5]), start=ZERO)
    top_ask_depth = sum((lv.size for lv in book.asks[:5]), start=ZERO)
    bid_cap = top_bid_depth * walk_fraction_cap
    ask_cap = top_ask_depth * walk_fraction_cap

    # Latency haircut: assume the first 'lat_ms' worth of the top level is gone.
    # Using 10% of top-level depth per 100 ms as a starting heuristic.
    hair = D(book_latency_ms) * D("0.001")  # 0.1 * ms/1000 = fraction per second

    def _haircut(levels: tuple, cap: Decimal) -> tuple:
        if not levels:
            return levels
        head = levels[0]
        new_size = max(ZERO, head.size - head.size * hair)
        new_size = min(new_size, cap if cap > ZERO else new_size)
        from yello.core.models import Level

        out = [Level(price=head.price, size=new_size)] if new_size > ZERO else []
        # Keep remaining levels unchanged, but clamp each to cap too.
        for lv in levels[1:]:
            clamped = min(lv.size, cap) if cap > ZERO else lv.size
            if clamped > ZERO:
                out.append(Level(price=lv.price, size=clamped))
        return tuple(out)

    return Orderbook(
        venue=book.venue,
        market_id=book.market_id,
        bids=_haircut(book.bids, bid_cap),
        asks=_haircut(book.asks, ask_cap),
        ts=book.ts,
        seq=book.seq,
    )
