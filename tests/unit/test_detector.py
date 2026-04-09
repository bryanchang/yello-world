"""Integration-style tests for the opportunity detectors (no network)."""

from __future__ import annotations

from yello.arb.detector import detect_crypto_opportunity, detect_prediction_yes_no
from yello.core.fees import FeeSchedule
from yello.core.models import Market, MarketPair, VenueKind
from yello.core.money import D


ZERO_FEES = FeeSchedule(taker_bps=D("0"), maker_bps=D("0"))


def _crypto_pair() -> MarketPair:
    return MarketPair(
        id="BTC-USDC",
        kind="crypto_x",
        legs=(
            Market(
                venue="binance",
                market_id="BTC/USDC",
                kind=VenueKind.CRYPTO_SPOT,
                base="BTC",
                quote="USDC",
            ),
            Market(
                venue="coinbase",
                market_id="BTC-USDC",
                kind=VenueKind.CRYPTO_SPOT,
                base="BTC",
                quote="USDC",
            ),
        ),
    )


def _pred_pair() -> MarketPair:
    return MarketPair(
        id="election-2028",
        kind="predmkt_yes_no",
        legs=(
            Market(
                venue="polymarket",
                market_id="cond-abc:YES",
                kind=VenueKind.PREDICTION_BINARY,
                base="cond-abc",
                quote="USD",
            ),
            Market(
                venue="kalshi",
                market_id="TICKER:NO",
                kind=VenueKind.PREDICTION_BINARY,
                base="TICKER",
                quote="USD",
            ),
        ),
    )


def test_detect_crypto_no_opportunity(book_factory):
    pair = _crypto_pair()
    a = book_factory("binance", "BTC/USDC",
                     bids=[("49990", "1")], asks=[("50010", "1")])
    b = book_factory("coinbase", "BTC-USDC",
                     bids=[("49995", "1")], asks=[("50005", "1")])
    opp = detect_crypto_opportunity(
        pair=pair,
        book_a=a, fees_a=ZERO_FEES,
        book_b=b, fees_b=ZERO_FEES,
        max_notional_usd=D("1000"),
        book_latency_ms=0,
        walk_fraction_cap=D("1"),
        min_venue_notional=D("0"),
    )
    assert opp is None


def test_detect_crypto_with_edge(book_factory):
    pair = _crypto_pair()
    # binance offers BTC at 50000, coinbase bids 50010 -> buy binance, sell coinbase
    a = book_factory("binance", "BTC/USDC",
                     bids=[("49990", "1")], asks=[("50000", "10")])
    b = book_factory("coinbase", "BTC-USDC",
                     bids=[("50010", "10")], asks=[("50020", "1")])
    opp = detect_crypto_opportunity(
        pair=pair,
        book_a=a, fees_a=ZERO_FEES,
        book_b=b, fees_b=ZERO_FEES,
        max_notional_usd=D("100000"),   # allows ~2 BTC
        book_latency_ms=0,
        walk_fraction_cap=D("1"),
        min_venue_notional=D("0"),
    )
    assert opp is not None
    assert opp.buy_venue == "binance"
    assert opp.sell_venue == "coinbase"
    assert opp.size_base > D("0")
    assert opp.expected_pnl > D("0")
    assert opp.pair_id == "BTC-USDC"


def test_detect_prediction_yes_no_edge(book_factory):
    pair = _pred_pair()
    yes = book_factory("polymarket", "cond-abc:YES",
                       bids=[], asks=[("0.40", "200")])
    no = book_factory("kalshi", "TICKER:NO",
                      bids=[], asks=[("0.55", "200")])
    opp = detect_prediction_yes_no(
        pair=pair,
        yes_book=yes, yes_fees=ZERO_FEES,
        no_book=no, no_fees=ZERO_FEES,
        max_notional_usd=D("50"),  # limits contracts to 50
    )
    assert opp is not None
    assert opp.size_base == D("50")
    # Per contract: 1 - 0.40 - 0.55 = 0.05; 50 * 0.05 = 2.5
    assert opp.expected_pnl == D("2.5")
    assert opp.kind == "predmkt_yes_no"
