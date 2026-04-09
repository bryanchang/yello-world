"""Polymarket CLOB adapter (read-only / level-0).

Public market data — order books, midpoint, markets list — is available
without a wallet or API key. Live trading would require Polygon USDC and
signed orders, which paper mode deliberately does not support.

Each Polymarket market has two outcomes (YES/NO), each with its own token
id. We expose one `Market` per outcome so the crypto book code path is
reused unchanged.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal

import httpx

from yello.adapters.base import ExchangeAdapter
from yello.core.fees import FeeSchedule, polymarket_fees
from yello.core.models import Level, Market, Orderbook, Outcome, VenueKind
from yello.core.money import D


class PolymarketAdapter(ExchangeAdapter):
    name = "polymarket"
    kind = VenueKind.PREDICTION_BINARY

    def __init__(self, *, host: str = "https://clob.polymarket.com", poll_interval_s: float = 1.5):
        self._host = host
        self._poll_interval_s = poll_interval_s
        self._http: httpx.AsyncClient | None = None
        self._fees = polymarket_fees()
        # market_id encoding: "<condition_id>:<YES|NO>" so callers never touch token_ids.
        self._markets_cache: dict[str, Market] = {}
        # map market_id -> token_id for book lookups
        self._token_ids: dict[str, str] = {}

    async def _ensure_http(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(base_url=self._host, timeout=15.0)
        return self._http

    async def load_markets(self) -> list[Market]:
        """Fetch open markets and flatten each into its YES and NO legs.

        Polymarket's /markets endpoint paginates; we take the first page
        for the registry and let `yello markets suggest` walk more if
        needed.
        """
        http = await self._ensure_http()
        r = await http.get("/markets")
        r.raise_for_status()
        data = r.json()
        markets_raw = data.get("data", []) if isinstance(data, dict) else data
        out: list[Market] = []
        for m in markets_raw:
            if m.get("closed") or m.get("archived"):
                continue
            cond_id = m.get("condition_id") or m.get("conditionId")
            if not cond_id:
                continue
            tokens = m.get("tokens") or []
            tick = D(m.get("minimum_tick_size", "0.01") or "0.01")
            min_size = D(m.get("minimum_order_size", "1") or "1")
            for t in tokens:
                outcome_str = (t.get("outcome") or "").upper()
                if outcome_str not in ("YES", "NO"):
                    continue
                outcome = Outcome.YES if outcome_str == "YES" else Outcome.NO
                market_id = f"{cond_id}:{outcome_str}"
                token_id = t.get("token_id") or t.get("tokenID")
                if not token_id:
                    continue
                mk = Market(
                    venue=self.name,
                    market_id=market_id,
                    kind=self.kind,
                    base=cond_id,
                    quote="USD",
                    tick_size=tick,
                    min_notional=min_size * tick,
                    outcome=outcome,
                    metadata={
                        "question": m.get("question", ""),
                        "end_date_iso": m.get("end_date_iso", ""),
                    },
                )
                self._markets_cache[market_id] = mk
                self._token_ids[market_id] = token_id
                out.append(mk)
        return out

    async def get_orderbook(self, market_id: str, depth: int = 20) -> Orderbook:
        token_id = self._token_ids.get(market_id)
        if token_id is None:
            # lazy populate — caller may not have run load_markets yet
            await self.load_markets()
            token_id = self._token_ids.get(market_id)
            if token_id is None:
                raise KeyError(f"unknown polymarket market_id: {market_id}")
        http = await self._ensure_http()
        r = await http.get("/book", params={"token_id": token_id})
        r.raise_for_status()
        raw = r.json()
        bids_raw = sorted(
            raw.get("bids", []), key=lambda x: D(x["price"]), reverse=True
        )[:depth]
        asks_raw = sorted(raw.get("asks", []), key=lambda x: D(x["price"]))[:depth]
        bids = tuple(Level(price=D(b["price"]), size=D(b["size"])) for b in bids_raw)
        asks = tuple(Level(price=D(a["price"]), size=D(a["size"])) for a in asks_raw)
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
        return m.min_notional if m else D("1")

    def tick_size(self, market_id: str) -> Decimal:
        m = self._markets_cache.get(market_id)
        return m.tick_size if m else D("0.01")

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None
