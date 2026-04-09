"""Tests for crypto cross-venue arbitrage math."""

from __future__ import annotations

from yello.arb.math_crypto import best_direction, walk_cross_books
from yello.core.fees import FeeSchedule
from yello.core.money import D, ZERO

ZERO_FEES = FeeSchedule(taker_bps=D("0"), maker_bps=D("0"))
FEES_10_BPS = FeeSchedule(taker_bps=D("10"), maker_bps=D("10"))
FEES_60_BPS = FeeSchedule(taker_bps=D("60"), maker_bps=D("60"))


def test_no_edge_when_books_not_crossed(book_factory):
    buy_book = book_factory(
        "binance", "BTC/USDC",
        bids=[("49990", "1")],
        asks=[("50010", "1")],
    )
    sell_book = book_factory(
        "coinbase", "BTC-USDC",
        bids=[("49995", "1")],
        asks=[("50015", "1")],
    )
    edge = walk_cross_books(
        buy_book=buy_book,
        buy_fees=ZERO_FEES,
        sell_book=sell_book,
        sell_fees=ZERO_FEES,
    )
    assert edge.total_size == ZERO
    assert edge.net_pnl == ZERO


def test_simple_crossed_book_with_zero_fees(book_factory):
    """Bid on sell venue exceeds ask on buy venue by $5 with 1 unit depth each."""
    buy_book = book_factory(
        "binance", "BTC/USDC",
        bids=[],
        asks=[("50000", "1")],
    )
    sell_book = book_factory(
        "coinbase", "BTC-USDC",
        bids=[("50005", "1")],
        asks=[],
    )
    edge = walk_cross_books(
        buy_book=buy_book,
        buy_fees=ZERO_FEES,
        sell_book=sell_book,
        sell_fees=ZERO_FEES,
    )
    assert edge.total_size == D("1")
    assert edge.gross_pnl == D("5")
    assert edge.fees == D("0")
    assert edge.net_pnl == D("5")


def test_fees_wipe_out_thin_edge(book_factory):
    """Gross edge $5 on $100k notional = 5 bps. At 10+10 bps taker,
    fees are $200 total, so the net edge is decisively negative."""
    buy_book = book_factory(
        "binance", "BTC/USDC",
        bids=[],
        asks=[("50000", "1")],
    )
    sell_book = book_factory(
        "coinbase", "BTC-USDC",
        bids=[("50005", "1")],
        asks=[],
    )
    edge = walk_cross_books(
        buy_book=buy_book,
        buy_fees=FEES_10_BPS,
        sell_book=sell_book,
        sell_fees=FEES_10_BPS,
    )
    # Net edge per unit = $5 - (50000*0.001 + 50005*0.001) = $5 - $100.005 < 0
    assert edge.total_size == ZERO
    assert edge.net_pnl == ZERO


def test_partial_fill_stops_at_loss_making_level(book_factory):
    """First level is a winner, second level would be a loser -> stop at
    the boundary, keeping only the profitable size."""
    buy_book = book_factory(
        "binance", "BTC/USDC",
        bids=[],
        asks=[
            ("50000", "0.5"),   # profitable w/ zero fees
            ("50010", "0.5"),   # loss vs 50005 bid
        ],
    )
    sell_book = book_factory(
        "coinbase", "BTC-USDC",
        bids=[("50005", "1")],
        asks=[],
    )
    edge = walk_cross_books(
        buy_book=buy_book,
        buy_fees=ZERO_FEES,
        sell_book=sell_book,
        sell_fees=ZERO_FEES,
    )
    assert edge.total_size == D("0.5")
    assert edge.net_pnl == D("2.5")  # 0.5 * (50005 - 50000)


def test_max_size_clamps_edge(book_factory):
    buy_book = book_factory(
        "binance", "BTC/USDC",
        bids=[],
        asks=[("50000", "10")],
    )
    sell_book = book_factory(
        "coinbase", "BTC-USDC",
        bids=[("50010", "10")],
        asks=[],
    )
    edge = walk_cross_books(
        buy_book=buy_book,
        buy_fees=ZERO_FEES,
        sell_book=sell_book,
        sell_fees=ZERO_FEES,
        max_size=D("2"),
    )
    assert edge.total_size == D("2")
    assert edge.net_pnl == D("20")   # 2 * 10


def test_best_direction_picks_the_profitable_way(book_factory):
    """Only a->b crosses; b->a should be ignored."""
    a = book_factory(
        "binance", "BTC/USDC",
        bids=[("49990", "1")],
        asks=[("50000", "1")],
    )
    b = book_factory(
        "coinbase", "BTC-USDC",
        bids=[("50005", "1")],
        asks=[("50015", "1")],
    )
    result = best_direction(
        book_a=a, fees_a=ZERO_FEES,
        book_b=b, fees_b=ZERO_FEES,
    )
    assert result is not None
    buy_venue, edge = result
    assert buy_venue == "binance"
    assert edge.net_pnl == D("5")


def test_best_direction_returns_none_if_nothing_crosses(book_factory):
    a = book_factory(
        "binance", "BTC/USDC",
        bids=[("49990", "1")],
        asks=[("50000", "1")],
    )
    b = book_factory(
        "coinbase", "BTC-USDC",
        bids=[("49995", "1")],
        asks=[("50005", "1")],
    )
    result = best_direction(
        book_a=a, fees_a=ZERO_FEES,
        book_b=b, fees_b=ZERO_FEES,
    )
    assert result is None
