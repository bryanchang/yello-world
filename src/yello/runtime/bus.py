"""Tiny asyncio pub/sub for book updates."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator

from yello.core.models import Orderbook


class BookBus:
    """Fan-out queue keyed by (venue, market_id)."""

    def __init__(self, maxsize: int = 64) -> None:
        self._maxsize = maxsize
        self._subs: dict[tuple[str, str], list[asyncio.Queue[Orderbook]]] = defaultdict(list)

    async def publish(self, book: Orderbook) -> None:
        key = (book.venue, book.market_id)
        for q in list(self._subs[key]):
            if q.full():
                # Drop oldest to keep the pipeline fresh.
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            await q.put(book)

    async def subscribe(self, venue: str, market_id: str) -> AsyncIterator[Orderbook]:
        q: asyncio.Queue[Orderbook] = asyncio.Queue(maxsize=self._maxsize)
        self._subs[(venue, market_id)].append(q)
        try:
            while True:
                yield await q.get()
        finally:
            self._subs[(venue, market_id)].remove(q)
