"""Market matching (crypto symbol normalization) tests."""

from __future__ import annotations

import pytest

from yello.matching.crypto import (
    CanonicalSymbol,
    equivalent,
    from_venue_symbol,
    to_venue_symbol,
)


def test_binance_symbol_format():
    assert to_venue_symbol("binance", CanonicalSymbol("BTC", "USDC")) == "BTC/USDC"


def test_coinbase_symbol_format():
    assert to_venue_symbol("coinbase", CanonicalSymbol("BTC", "USDC")) == "BTC-USDC"


def test_round_trip_binance():
    sym = CanonicalSymbol("ETH", "USDT")
    venue_sym = to_venue_symbol("binance", sym)
    assert from_venue_symbol("binance", venue_sym) == sym


def test_round_trip_coinbase():
    sym = CanonicalSymbol("ETH", "USDC")
    venue_sym = to_venue_symbol("coinbase", sym)
    assert from_venue_symbol("coinbase", venue_sym) == sym


def test_unknown_venue_raises():
    with pytest.raises(ValueError):
        to_venue_symbol("bitmex", CanonicalSymbol("BTC", "USDT"))


def test_usdt_is_not_usd():
    """USDT and USD are distinct assets; basis risk is real."""
    a = CanonicalSymbol("BTC", "USDT")
    b = CanonicalSymbol("BTC", "USD")
    assert not equivalent(a, b)


def test_usdc_equivalence_across_venues():
    a = CanonicalSymbol("BTC", "USDC")
    b = CanonicalSymbol("BTC", "USDC")
    assert equivalent(a, b)
