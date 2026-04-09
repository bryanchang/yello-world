"""Prediction market arb math tests."""

from __future__ import annotations

from yello.arb.math_prediction import walk_cross_side, walk_same_side
from yello.core.fees import FeeSchedule
from yello.core.money import D, ZERO

ZERO_FEES = FeeSchedule(taker_bps=D("0"), maker_bps=D("0"))


def test_yes_no_arb_when_sum_under_one(book_factory):
    """Polymarket YES @ 0.45 ask, Kalshi NO @ 0.50 ask -> combined $0.95,
    guarantees $1 payout = $0.05 per contract risk-free (zero fees)."""
    yes = book_factory(
        "polymarket", "cond:YES",
        bids=[],
        asks=[("0.45", "100")],
    )
    no = book_factory(
        "kalshi", "TICKER:NO",
        bids=[],
        asks=[("0.50", "100")],
    )
    edge = walk_cross_side(
        yes_book=yes, yes_fees=ZERO_FEES,
        no_book=no, no_fees=ZERO_FEES,
    )
    assert edge.total_contracts == D("100")
    assert edge.net_pnl == D("5")  # 100 * (1 - 0.95)


def test_yes_no_no_edge_when_sum_equals_one(book_factory):
    yes = book_factory(
        "polymarket", "cond:YES",
        bids=[],
        asks=[("0.55", "100")],
    )
    no = book_factory(
        "kalshi", "TICKER:NO",
        bids=[],
        asks=[("0.45", "100")],
    )
    edge = walk_cross_side(
        yes_book=yes, yes_fees=ZERO_FEES,
        no_book=no, no_fees=ZERO_FEES,
    )
    assert edge.total_contracts == ZERO
    assert edge.net_pnl == ZERO


def test_yes_no_size_limited_by_thinner_leg(book_factory):
    yes = book_factory(
        "polymarket", "cond:YES",
        bids=[],
        asks=[("0.45", "30")],
    )
    no = book_factory(
        "kalshi", "TICKER:NO",
        bids=[],
        asks=[("0.50", "500")],
    )
    edge = walk_cross_side(
        yes_book=yes, yes_fees=ZERO_FEES,
        no_book=no, no_fees=ZERO_FEES,
    )
    assert edge.total_contracts == D("30")
    assert edge.net_pnl == D("1.5")


def test_same_side_arb(book_factory):
    """YES on venue A at ask 0.40, YES on venue B at bid 0.45 -> buy A, sell B."""
    cheap = book_factory(
        "polymarket", "cond:YES",
        bids=[("0.38", "50")],
        asks=[("0.40", "50")],
    )
    rich = book_factory(
        "kalshi", "TICKER:YES",
        bids=[("0.45", "50")],
        asks=[("0.47", "50")],
    )
    edge = walk_same_side(
        cheap_book=cheap, cheap_fees=ZERO_FEES,
        rich_book=rich, rich_fees=ZERO_FEES,
    )
    assert edge.total_contracts == D("50")
    assert edge.net_pnl == D("2.5")   # 50 * 0.05


def test_same_side_no_edge_when_not_crossed(book_factory):
    cheap = book_factory(
        "polymarket", "cond:YES",
        bids=[("0.38", "50")],
        asks=[("0.42", "50")],
    )
    rich = book_factory(
        "kalshi", "TICKER:YES",
        bids=[("0.40", "50")],
        asks=[("0.44", "50")],
    )
    edge = walk_same_side(
        cheap_book=cheap, cheap_fees=ZERO_FEES,
        rich_book=rich, rich_fees=ZERO_FEES,
    )
    assert edge.total_contracts == ZERO
