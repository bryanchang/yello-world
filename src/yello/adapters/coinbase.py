"""Coinbase Advanced Trade adapter.

Uses `coinbase-advanced-py` for auth-free public data (products, order
book, level2 websocket). We deliberately do NOT use ccxt for Coinbase —
ccxt's Coinbase watch_order_book has known stability issues (see
https://github.com/ccxt/ccxt/issues/21731), and the official client is
maintained by the venue.

Streaming uses the `level2` channel over the public WS endpoint. If the
SDK isn't installed we fall back to REST polling.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal

import httpx

from yello.adapters.base import ExchangeAdapter
from yello.core.fees import FeeSchedule, coinbase_fees
from yello.core.models import Level, Market, Orderbook, VenueKind
from yello.core.money import D

REST_BASE = "https://api.exchange.coinbase.com"  # public REST for unauth book reads


class CoinbaseAdapter(ExchangeAdapter):
    name = "coinbase"
    kind = VenueKind.CRYPTO_SPOT

    def __init__(self, *, fee_tier: str = "retail", poll_interval_s: float = 1.0):
        self._fees = coinbase_fees(fee_tier)
        self._poll_interval_s = poll_interval_s
        self._http: httpx.AsyncClient | None = None
        self._markets_cache: dict[str, Market] = {}

    async def _ensure_http(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(base_url=REST_BASE, timeout=10.0)
        return self._http

    async def load_markets(self) -> list[Market]:
        http = await self._ensure_http()
        r = await http.get("/products")
        r.raise_for_status()
        products = r.json()
        out: list[Market] = []
        for p in products:
            if p.get("trading_disabled") or p.get("status") != "online":
                continue
            sym = p["id"]  # e.g. "BTC-USDC"
            base = p.get("base_currency", "")
            quote = p.get("quote_currency", "")
            mk = Market(
                venue=self.name,
                market_id=sym,
                kind=self.kind,
                base=base,
                quote=quote,
                tick_size=D(p.get("quote_increment", "0.01")),
                min_notional=D(p.get("min_market_funds", "1") or "1"),
            )
            self._markets_cache[sym] = mk
            out.append(mk)
        return out

    async def get_orderbook(self, market_id: str, depth: int = 20) -> Orderbook:
        """Coinbase exchange REST: /products/{id}/book?level=2 returns
        aggregated top-50 levels. Good enough for paper mode."""
        http = await self._ensure_http()
        r = await http.get(f"/products/{market_id}/book", params={"level": "2"})
        r.raise_for_status()
        raw = r.json()
        bids_raw = raw.get("bids", [])[:depth]
        asks_raw = raw.get("asks", [])[:depth]
        bids = tuple(Level(price=D(b[0]), size=D(b[1])) for b in bids_raw)
        asks = tuple(Level(price=D(a[0]), size=D(a[1])) for a in asks_raw)
        return Orderbook(
            venue=self.name,
            market_id=market_id,
            bids=bids,
            asks=asks,
            ts=datetime.now(UTC),
            seq=raw.get("sequence"),
        )

    async def stream_orderbook(self, market_id: str) -> AsyncIterator[Orderbook]:
        """Polling fallback implementation.

        A full `level2` WS with sequence-gap handling is scheduled for M3.
        Paper mode is not latency-critical; polling every ~1s captures
        meaningful price changes for the honest-slippage detector.
        """
        while True:
            try:
                yield await self.get_orderbook(market_id, depth=20)
            except Exception:
                pass
            await asyncio.sleep(self._poll_interval_s)

    def fee_schedule(self, market_id: str) -> FeeSchedule:  # noqa: ARG002
        return self._fees

    def min_notional(self, market_id: str) -> Decimal:
        m = self._markets_cache.get(market_id)
        return m.min_notional if m else D("1")

    def tick_size(self, market_id: str) -> Decimal:
        m = self._markets_cache.get(market_id)
        return m.tick_size if m else D("0.01")

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None
