"""Fee schedule tests."""

from __future__ import annotations

from decimal import Decimal

import pytest

from yello.core.fees import (
    binance_fees,
    coinbase_fees,
    kalshi_fees,
    kalshi_trading_fee,
    polymarket_fees,
)
from yello.core.models import Side
from yello.core.money import D


def test_binance_taker_fee_10bps():
    fees = binance_fees()
    fee = fees.fee(price=D("50000"), size=D("0.01"), side=Side.BUY)
    # 50000 * 0.01 * 0.0010 = 0.5
    assert fee == D("0.5")


def test_coinbase_retail_fee_60bps():
    fees = coinbase_fees("retail")
    fee = fees.fee(price=D("50000"), size=D("0.01"), side=Side.BUY)
    # 500 * 0.006 = 3
    assert fee == D("3.0")


def test_coinbase_advanced_fee_40bps():
    fees = coinbase_fees("advanced")
    fee = fees.fee(price=D("50000"), size=D("0.01"), side=Side.BUY)
    assert fee == D("2.0")


def test_polymarket_fees_zero():
    fees = polymarket_fees()
    assert fees.fee(price=D("0.5"), size=D("100"), side=Side.BUY) == D("0")


def test_kalshi_fee_formula_matches_docs():
    """Kalshi fee at the worst-case p=0.5 is ceil(0.07 * 0.25 * n * 100) cents.

    For 100 contracts at $0.50, that's ceil(0.07 * 0.25 * 100 * 100) = 175 cents = $1.75.
    """
    fee = kalshi_trading_fee(price=D("0.5"), size=D("100"), side=Side.BUY)
    assert fee == D("1.75")


def test_kalshi_fee_is_zero_at_endpoints():
    # At p=0 or p=1 the contract is certain; fee formula yields 0.
    assert kalshi_trading_fee(price=D("0"), size=D("100"), side=Side.BUY) == D("0")
    assert kalshi_trading_fee(price=D("1"), size=D("100"), side=Side.BUY) == D("0")


def test_kalshi_fee_schedule_wrapper_uses_custom():
    schedule = kalshi_fees()
    fee = schedule.fee(price=D("0.5"), size=D("100"), side=Side.BUY)
    assert fee == D("1.75")


def test_kalshi_fee_always_ceils_up():
    """0.07 * 0.51 * 0.49 * 1 * 100 ≈ 1.749 cents -> ceil to 2 cents."""
    fee = kalshi_trading_fee(price=D("0.51"), size=D("1"), side=Side.BUY)
    # = 0.02 dollars
    assert fee == D("0.02")
