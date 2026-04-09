"""Common exchange adapter interface.

Every venue — crypto spot or prediction market — implements this Protocol.
Strategies only ever see `Orderbook`, `Market`, and `FeeSchedule`, never
venue-specific SDK types.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Protocol, runtime_checkable

from yello.core.fees import FeeSchedule
from yello.core.models import Market, Orderbook, VenueKind


@runtime_checkable
class ExchangeAdapter(Protocol):
    name: str
    kind: VenueKind

    async def load_markets(self) -> list[Market]:
        """Discover tradeable markets. May be cached by the adapter."""
        ...

    async def get_orderbook(self, market_id: str, depth: int = 20) -> Orderbook:
        """One-shot REST snapshot of the top-of-book."""
        ...

    async def stream_orderbook(self, market_id: str) -> AsyncIterator[Orderbook]:
        """Continuous book updates. Implementations should reconnect on error
        and yield a fresh `Orderbook` on every meaningful change."""
        ...

    def fee_schedule(self, market_id: str) -> FeeSchedule:
        """Per-market fee schedule. Most venues return a shared schedule."""
        ...

    def min_notional(self, market_id: str) -> Decimal:
        ...

    def tick_size(self, market_id: str) -> Decimal:
        ...

    async def close(self) -> None:
        """Release sockets, http clients, etc."""
        ...
