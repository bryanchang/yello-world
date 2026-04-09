"""Factory that maps config venue names to adapter instances."""

from __future__ import annotations

from yello.adapters.base import ExchangeAdapter
from yello.adapters.binance import BinanceAdapter
from yello.adapters.coinbase import CoinbaseAdapter
from yello.adapters.kalshi import KalshiAdapter
from yello.adapters.polymarket import PolymarketAdapter
from yello.settings import EnvSettings, VenueCfg


def build_adapter(name: str, cfg: VenueCfg, env: EnvSettings) -> ExchangeAdapter:
    if name == "binance":
        return BinanceAdapter()
    if name == "coinbase":
        return CoinbaseAdapter()
    if name == "polymarket":
        return PolymarketAdapter(host=cfg.host or env.polymarket_host)
    if name == "kalshi":
        return KalshiAdapter(
            env=cfg.env or env.kalshi_env,
            host_demo=cfg.host_demo or "https://demo-api.kalshi.co/trade-api/v2",
            host_prod=cfg.host_prod or "https://api.elections.kalshi.com/trade-api/v2",
        )
    raise ValueError(f"unknown venue: {name}")
