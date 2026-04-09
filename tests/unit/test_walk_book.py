"""Walk-the-book fill simulator tests."""

from __future__ import annotations

from yello.core.models import Side
from yello.core.money import D
from yello.execution.fills import walk_book


def test_buy_fills_from_single_level(book_factory):
    book = book_factory(
        "binance", "BTC/USDC",
        bids=[("50000", "1")],
        asks=[("50010", "1")],
    )
    sim = walk_book(book=book, side=Side.BUY, size=D("0.5"))
    assert sim.filled_size == D("0.5")
    assert sim.vwap == D("50010")
    assert sim.remaining == D("0")


def test_buy_walks_multiple_levels(book_factory):
    book = book_factory(
        "binance", "BTC/USDC",
        bids=[("50000", "1")],
        asks=[
            ("50010", "0.4"),
            ("50015", "0.6"),
        ],
    )
    sim = walk_book(book=book, side=Side.BUY, size=D("1.0"))
    # VWAP = (50010*0.4 + 50015*0.6) / 1 = 20004 + 30009 = 50013
    assert sim.filled_size == D("1.0")
    assert sim.vwap == D("50013")
    assert sim.remaining == D("0")


def test_buy_unable_to_fill_full_size(book_factory):
    book = book_factory(
        "coinbase", "BTC-USDC",
        bids=[("50000", "1")],
        asks=[("50010", "0.3")],
    )
    sim = walk_book(book=book, side=Side.BUY, size=D("1.0"))
    assert sim.filled_size == D("0.3")
    assert sim.remaining == D("0.7")


def test_sell_fills_against_bids(book_factory):
    book = book_factory(
        "coinbase", "BTC-USDC",
        bids=[
            ("50005", "0.5"),
            ("50000", "1.0"),
        ],
        asks=[("50010", "1")],
    )
    sim = walk_book(book=book, side=Side.SELL, size=D("1.0"))
    # 0.5 @ 50005, 0.5 @ 50000 -> vwap = (25002.5 + 25000) / 1 = 50002.5
    assert sim.filled_size == D("1.0")
    assert sim.vwap == D("50002.5")
    assert sim.remaining == D("0")
