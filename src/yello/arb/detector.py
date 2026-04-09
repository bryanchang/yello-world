"""Turn live orderbook snapshots into `Opportunity` records."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from yello.arb.math_crypto import apply_latency_haircut, best_direction
from yello.arb.math_prediction import walk_cross_side, walk_same_side
from yello.arb.sizer import cap_by_min_notional, cap_by_notional, round_lot
from yello.core.fees import FeeSchedule
from yello.core.models import MarketPair, Opportunity, Orderbook
from yello.core.money import ZERO


def detect_crypto_opportunity(
    *,
    pair: MarketPair,
    book_a: Orderbook,
    fees_a: FeeSchedule,
    book_b: Orderbook,
    fees_b: FeeSchedule,
    max_notional_usd: Decimal,
    book_latency_ms: int,
    walk_fraction_cap: Decimal,
    min_venue_notional: Decimal,
) -> Opportunity | None:
    """Run crypto arb detection on a pair with honest latency/slippage."""
    book_a_h = apply_latency_haircut(
        book_a, book_latency_ms=book_latency_ms, walk_fraction_cap=walk_fraction_cap
    )
    book_b_h = apply_latency_haircut(
        book_b, book_latency_ms=book_latency_ms, walk_fraction_cap=walk_fraction_cap
    )
    result = best_direction(
        book_a=book_a_h,
        fees_a=fees_a,
        book_b=book_b_h,
        fees_b=fees_b,
    )
    if result is None:
        return None
    buy_venue_name, edge = result
    if edge.total_size <= ZERO or edge.net_pnl <= ZERO:
        return None

    # Clamp size to risk notional using buy-side VWAP as the reference.
    reference = edge.buy_vwap if edge.buy_vwap > ZERO else edge.sell_vwap
    if reference <= ZERO:
        return None
    size = cap_by_notional(
        size=edge.total_size,
        reference_price=reference,
        max_notional=max_notional_usd,
    )
    size = cap_by_min_notional(
        size=size, reference_price=reference, min_notional=min_venue_notional
    )
    size = round_lot(size)
    if size <= ZERO:
        return None

    # Recompute edge metrics at the clamped size (linear under the
    # originally-walked range; safe because we never walked past the
    # last profitable level).
    scale = size / edge.total_size if edge.total_size > ZERO else ZERO
    gross = edge.gross_pnl * scale
    fees = edge.fees * scale
    net = gross - fees
    per_unit_net = (net / size) if size > ZERO else ZERO

    sell_venue_name = book_b.venue if buy_venue_name == book_a.venue else book_a.venue
    buy_book_hash = book_a_h.hash_snapshot() if buy_venue_name == book_a.venue else book_b_h.hash_snapshot()
    sell_book_hash = book_b_h.hash_snapshot() if buy_venue_name == book_a.venue else book_a_h.hash_snapshot()

    buy_market = _lookup_market_id(pair, buy_venue_name)
    sell_market = _lookup_market_id(pair, sell_venue_name)

    return Opportunity(
        id=str(uuid.uuid4()),
        pair_id=pair.id,
        kind="crypto_x",
        buy_venue=buy_venue_name,
        sell_venue=sell_venue_name,
        buy_market=buy_market,
        sell_market=sell_market,
        size_base=size,
        gross_edge=gross / size if size > ZERO else ZERO,
        fees=fees,
        net_edge=per_unit_net,
        expected_pnl=net,
        ts=datetime.now(UTC),
        books_hash=f"{buy_book_hash}/{sell_book_hash}",
    )


def detect_prediction_yes_no(
    *,
    pair: MarketPair,
    yes_book: Orderbook,
    yes_fees: FeeSchedule,
    no_book: Orderbook,
    no_fees: FeeSchedule,
    max_notional_usd: Decimal,
) -> Opportunity | None:
    """Cross-side (YES+NO) arb detector. Max contracts = notional
    cap because each pair costs at most $1 in total."""
    max_contracts = max_notional_usd  # $1 per contract worst case
    edge = walk_cross_side(
        yes_book=yes_book,
        yes_fees=yes_fees,
        no_book=no_book,
        no_fees=no_fees,
        max_contracts=max_contracts,
    )
    if edge.total_contracts <= ZERO or edge.net_pnl <= ZERO:
        return None
    yes_leg = _leg_for_venue(pair, yes_book.venue)
    no_leg = _leg_for_venue(pair, no_book.venue)
    return Opportunity(
        id=str(uuid.uuid4()),
        pair_id=pair.id,
        kind="predmkt_yes_no",
        buy_venue=yes_book.venue,        # we buy YES here
        sell_venue=no_book.venue,        # and buy NO here; 'sell' naming is forced by the schema
        buy_market=yes_leg,
        sell_market=no_leg,
        size_base=edge.total_contracts,
        gross_edge=edge.gross_pnl / edge.total_contracts if edge.total_contracts else ZERO,
        fees=edge.fees,
        net_edge=edge.per_contract_net_edge,
        expected_pnl=edge.net_pnl,
        ts=datetime.now(UTC),
        books_hash=f"{yes_book.hash_snapshot()}/{no_book.hash_snapshot()}",
    )


def detect_prediction_same_side(
    *,
    pair: MarketPair,
    book_a: Orderbook,
    fees_a: FeeSchedule,
    book_b: Orderbook,
    fees_b: FeeSchedule,
    max_notional_usd: Decimal,
) -> Opportunity | None:
    """Same-outcome cross-venue arb (e.g. YES@A < YES@B)."""
    max_contracts = max_notional_usd

    forward = walk_same_side(
        cheap_book=book_a,
        cheap_fees=fees_a,
        rich_book=book_b,
        rich_fees=fees_b,
        max_contracts=max_contracts,
    )
    reverse = walk_same_side(
        cheap_book=book_b,
        cheap_fees=fees_b,
        rich_book=book_a,
        rich_fees=fees_a,
        max_contracts=max_contracts,
    )
    candidates = []
    if forward.net_pnl > ZERO:
        candidates.append((book_a.venue, book_b.venue, forward))
    if reverse.net_pnl > ZERO:
        candidates.append((book_b.venue, book_a.venue, reverse))
    if not candidates:
        return None
    buy_venue, sell_venue, edge = max(candidates, key=lambda c: c[2].net_pnl)
    return Opportunity(
        id=str(uuid.uuid4()),
        pair_id=pair.id,
        kind="predmkt_same_side",
        buy_venue=buy_venue,
        sell_venue=sell_venue,
        buy_market=_lookup_market_id(pair, buy_venue),
        sell_market=_lookup_market_id(pair, sell_venue),
        size_base=edge.total_contracts,
        gross_edge=edge.gross_pnl / edge.total_contracts if edge.total_contracts else ZERO,
        fees=edge.fees,
        net_edge=edge.per_contract_net_edge,
        expected_pnl=edge.net_pnl,
        ts=datetime.now(UTC),
        books_hash=f"{book_a.hash_snapshot()}/{book_b.hash_snapshot()}",
    )


def _lookup_market_id(pair: MarketPair, venue: str) -> str:
    for leg in pair.legs:
        if leg.venue == venue:
            return leg.market_id
    raise KeyError(f"venue {venue} not in pair {pair.id}")


def _leg_for_venue(pair: MarketPair, venue: str) -> str:
    return _lookup_market_id(pair, venue)


