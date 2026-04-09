"""Kick off an `stream_orderbook` task per (venue, market_id) and fan
out to the bus."""

from __future__ import annotations

import asyncio

from loguru import logger

from yello.adapters.base import ExchangeAdapter
from yello.runtime.bus import BookBus


async def run_feed(adapter: ExchangeAdapter, market_id: str, bus: BookBus) -> None:
    """One long-running task per market. Publishes every book update."""
    logger.info("feed: starting {}/{}", adapter.name, market_id)
    try:
        async for book in adapter.stream_orderbook(market_id):
            await bus.publish(book)
    except asyncio.CancelledError:
        logger.info("feed: cancelled {}/{}", adapter.name, market_id)
        raise
    except Exception as e:  # noqa: BLE001
        logger.exception("feed {}/{} crashed: {}", adapter.name, market_id, e)
