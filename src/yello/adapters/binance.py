"""Binance adapter via ccxt.

ccxt supports async REST through `ccxt.async_support`. Streaming books is
ideally done via ccxt.pro's `watch_order_book`; if ccxt.pro isn't available
we fall back to polling REST at a low frequency. This keeps tests runnable
without the ccxt.pro license.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal

from yello.adapters.base import ExchangeAdapter
from yello.core.fees import FeeSchedule, binance_fees
from yello.core.models import Level, Market, Orderbook, VenueKind
from yello.core.money import D


class BinanceAdapter(ExchangeAdapter):
    name = "binance"
    kind = VenueKind.CRYPTO_SPOT

    def __init__(self, *, symbols: list[str] | None = None, poll_interval_s: float = 1.0):
        self._symbols = symbols or []
        self._poll_interval_s = poll_interval_s
        self._client = None
        self._fees = binance_fees()
        self._markets_cache: dict[str, Market] = {}

    async def _ensure_client(self):
        if self._client is None:
            import ccxt.async_support as ccxt  # imported lazily

            self._client = ccxt.binance({"enableRateLimit": True})
        return self._client

    async def load_markets(self) -> list[Market]:
        client = await self._ensure_client()
        raw = await client.load_markets()
        out: list[Market] = []
        for sym, m in raw.items():
            if not m.get("spot"):
                continue
            base = m.get("base", "")
            quote = m.get("quote", "")
            tick = D(m.get("precision", {}).get("price", "0.01") or "0.01")
            min_not = D(
                (m.get("limits", {}).get("cost", {}) or {}).get("min") or "1"
            )
            mk = Market(
                venue=self.name,
                market_id=sym,
                kind=self.kind,
                base=base,
                quote=quote,
                tick_size=tick,
                min_notional=min_not,
            )
            self._markets_cache[sym] = mk
            out.append(mk)
        return out

    async def get_orderbook(self, market_id: str, depth: int = 20) -> Orderbook:
        client = await self._ensure_client()
        raw = await client.fetch_order_book(market_id, limit=depth)
        return _normalize_ccxt_book(raw, venue=self.name, market_id=market_id)

    async def stream_orderbook(self, market_id: str) -> AsyncIterator[Orderbook]:
        """Best-effort streaming.

        Tries `watch_order_book` (ccxt.pro); falls back to REST polling at
        `poll_interval_s`. The paper-trading loop is not latency-critical.
        """
        client = await self._ensure_client()
        watch = getattr(client, "watch_order_book", None)
        if watch is not None:
            while True:
                try:
                    raw = await watch(market_id)
                    yield _normalize_ccxt_book(raw, venue=self.name, market_id=market_id)
                except Exception:
                    await asyncio.sleep(1.0)
                    continue
        else:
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
        if self._client is not None:
            await self._client.close()
            self._client = None


def _normalize_ccxt_book(raw: dict, *, venue: str, market_id: str) -> Orderbook:
    """ccxt orderbooks are `{'bids': [[p,s],...], 'asks': [[p,s],...], 'timestamp': ms}`."""
    bids = tuple(Level(price=D(p), size=D(s)) for p, s in (raw.get("bids") or []))
    asks = tuple(Level(price=D(p), size=D(s)) for p, s in (raw.get("asks") or []))
    ts_ms = raw.get("timestamp")
    ts = (
        datetime.fromtimestamp(ts_ms / 1000, tz=UTC)
        if ts_ms
        else datetime.now(UTC)
    )
    return Orderbook(venue=venue, market_id=market_id, bids=bids, asks=asks, ts=ts)
