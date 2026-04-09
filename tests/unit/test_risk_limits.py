"""Risk gate tests."""

from __future__ import annotations

from datetime import UTC, datetime

from yello.core.models import Opportunity
from yello.core.money import D, ZERO
from yello.risk.limits import (
    check_daily_loss,
    check_gross_exposure,
    check_min_edge,
    check_notional,
    evaluate_all,
)
from yello.settings import RiskCfg


def _crypto_opp(net_edge: str, size: str = "0.1") -> Opportunity:
    ne = D(net_edge)
    return Opportunity(
        id="test",
        pair_id="BTC-USDC",
        kind="crypto_x",
        buy_venue="binance",
        sell_venue="coinbase",
        buy_market="BTC/USDC",
        sell_market="BTC-USDC",
        size_base=D(size),
        gross_edge=ne + D("0.1"),
        fees=D("0.1") * D(size),
        net_edge=ne,
        expected_pnl=ne * D(size),
        ts=datetime(2026, 1, 1, tzinfo=UTC),
        books_hash="abcdef",
    )


def _pred_opp(net_edge: str, size: str = "100") -> Opportunity:
    ne = D(net_edge)
    return Opportunity(
        id="test",
        pair_id="ev",
        kind="predmkt_yes_no",
        buy_venue="polymarket",
        sell_venue="kalshi",
        buy_market="cond:YES",
        sell_market="TICKER:NO",
        size_base=D(size),
        gross_edge=ne + D("0.01"),
        fees=D("0.01") * D(size),
        net_edge=ne,
        expected_pnl=ne * D(size),
        ts=datetime(2026, 1, 1, tzinfo=UTC),
        books_hash="abcdef",
    )


def test_daily_loss_gate_blocks_after_limit_hit():
    cfg = RiskCfg(daily_loss_limit_usd=100)
    r = check_daily_loss(cfg, realized_today=D("-100.01"))
    assert not r.allowed
    assert r.reason == "daily_loss_limit"


def test_daily_loss_gate_allows_when_healthy():
    cfg = RiskCfg(daily_loss_limit_usd=100)
    r = check_daily_loss(cfg, realized_today=D("-50"))
    assert r.allowed


def test_gross_exposure_gate():
    cfg = RiskCfg(max_gross_exposure_usd=1000)
    assert not check_gross_exposure(cfg, current_exposure=D("1000.01")).allowed
    assert check_gross_exposure(cfg, current_exposure=D("500")).allowed


def test_min_edge_prediction_blocks_tiny_edge():
    cfg = RiskCfg(min_net_edge_usd_prediction=0.02)
    opp = _pred_opp("0.01")
    r = check_min_edge(opp, cfg)
    assert not r.allowed
    assert r.reason == "below_min_edge_usd"


def test_min_edge_prediction_allows_big_edge():
    cfg = RiskCfg(min_net_edge_usd_prediction=0.01)
    opp = _pred_opp("0.05")
    assert check_min_edge(opp, cfg).allowed


def test_notional_gate_prediction_blocks_oversize():
    cfg = RiskCfg(max_notional_per_trade_usd=500)
    opp = _pred_opp("0.05", size="1000")
    r = check_notional(opp, cfg)
    assert not r.allowed
    assert r.reason == "over_max_notional"


def test_evaluate_all_short_circuits_on_first_fail():
    cfg = RiskCfg(max_notional_per_trade_usd=50)
    opp = _pred_opp("0.05", size="200")
    r = evaluate_all(opp, cfg)
    assert not r.allowed
    assert r.reason == "over_max_notional"


def test_evaluate_all_allows_clean_opportunity():
    cfg = RiskCfg(
        max_notional_per_trade_usd=500,
        max_gross_exposure_usd=2500,
        daily_loss_limit_usd=100,
        min_net_edge_usd_prediction=0.01,
    )
    opp = _pred_opp("0.05", size="100")
    r = evaluate_all(opp, cfg, realized_today=ZERO, current_exposure=ZERO)
    assert r.allowed
