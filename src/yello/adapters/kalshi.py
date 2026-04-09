"""Kalshi adapter (public market data, demo env).

Kalshi's public endpoints (`/markets`, `/markets/{ticker}/orderbook`) do
not require authentication for read-only data. We default to the demo
environment (`demo-api.kalshi.co`) for paper mode. Live prod only
requires a switch of host + a signed-request path that we do NOT
implement here.

Like Polymarket, each Kalshi market has YES and NO sides. Kalshi
publishes both in a single orderbook payload; we expose them as two
`Market` entries and two `Orderbook` views for symmetry.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal

import httpx

from yello.adapters.base import ExchangeAdapter
from yello.core.fees import FeeSchedule, kalshi_fees
from yello.core.models import Level, Market, Orderbook, Outcome, VenueKind
from yello.core.money import D


class KalshiAdapter(ExchangeAdapter):
    name = "kalshi"
    kind = VenueKind.PREDICTION_BINARY

    def __init__(
        self,
        *,
        env: str = "demo",
        host_demo: str = "https://demo-api.kalshi.co/trade-api/v2",
        host_prod: str = "https://api.elections.kalshi.com/trade-api/v2",
        poll_interval_s: float = 1.5,
    ):
        self._host = host_demo if env == "demo" else host_prod
        self._poll_interval_s = poll_interval_s
        self._http: httpx.AsyncClient | None = None
        self._fees = kalshi_fees()
        self._markets_cache: dict[str, Market] = {}

    async def _ensure_http(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(base_url=self._host, timeout=15.0)
        return self._http

    async def load_markets(self) -> list[Market]:
        http = await self._ensure_http()
        r = await http.get("/markets", params={"limit": 200, "status": "open"})
        r.raise_for_status()
        data = r.json()
        out: list[Market] = []
        for m in data.get("markets", []):
            ticker = m.get("ticker")
            if not ticker:
                continue
            # We expose the ticker twice, once per outcome.
            for outcome in (Outcome.YES, Outcome.NO):
                market_id = f"{ticker}:{outcome.value}"
                mk = Market(
                    venue=self.name,
                    market_id=market_id,
                    kind=self.kind,
                    base=ticker,
                    quote="USD",
                    tick_size=D("0.01"),
                    min_notional=D("0.01"),
                    outcome=outcome,
                    metadata={
                        "title": m.get("title", ""),
                        "close_time": m.get("close_time", ""),
                    },
                )
                self._markets_cache[market_id] = mk
                out.append(mk)
        return out

    async def get_orderbook(self, market_id: str, depth: int = 20) -> Orderbook:
        """Kalshi returns a single orderbook per ticker containing both
        YES and NO levels. We split by outcome.

        Kalshi prices levels in cents (integer 1..99). We normalize to
        dollars (0.01..0.99) to match Polymarket and keep the arb math
        venue-agnostic.
        """
        try:
            ticker, outcome_str = market_id.split(":")
            outcome = Outcome(outcome_str)
        except ValueError as e:
            raise KeyError(f"bad kalshi market_id: {market_id}") from e

        http = await self._ensure_http()
        r = await http.get(f"/markets/{ticker}/orderbook", params={"depth": depth})
        r.raise_for_status()
        raw = r.json()
        book = raw.get("orderbook", {})
        yes_levels = book.get("yes", []) or []
        no_levels = book.get("no", []) or []

        def _norm(levels: list[list[int]]) -> list[Level]:
            # Kalshi format: list of [price_cents, size]. These are
            # *resting bids* for the YES or NO side. An ask on the YES side
            # is derived from the NO side as (100 - no_bid_cents).
            return [
                Level(price=D(p) / D(100), size=D(s))
                for p, s in levels
                if p is not None and s is not None
            ]

        yes_bids = _norm(yes_levels)
        no_bids = _norm(no_levels)

        if outcome is Outcome.YES:
            bids = tuple(sorted(yes_bids, key=lambda lv: lv.price, reverse=True))
            # asks on YES = 1 - NO bids (in ascending price order)
            asks = tuple(
                sorted(
                    (Level(price=D("1") - lv.price, size=lv.size) for lv in no_bids),
                    key=lambda lv: lv.price,
                )
            )
        else:
            bids = tuple(sorted(no_bids, key=lambda lv: lv.price, reverse=True))
            asks = tuple(
                sorted(
                    (Level(price=D("1") - lv.price, size=lv.size) for lv in yes_bids),
                    key=lambda lv: lv.price,
                )
            )

        return Orderbook(
            venue=self.name,
            market_id=market_id,
            bids=bids,
            asks=asks,
            ts=datetime.now(UTC),
        )

    async def stream_orderbook(self, market_id: str) -> AsyncIterator[Orderbook]:
        while True:
            try:
                yield await self.get_orderbook(market_id)
            except Exception:
                pass
            await asyncio.sleep(self._poll_interval_s)

    def fee_schedule(self, market_id: str) -> FeeSchedule:  # noqa: ARG002
        return self._fees

    def min_notional(self, market_id: str) -> Decimal:
        m = self._markets_cache.get(market_id)
        return m.min_notional if m else D("0.01")

    def tick_size(self, market_id: str) -> Decimal:
        m = self._markets_cache.get(market_id)
        return m.tick_size if m else D("0.01")

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None
