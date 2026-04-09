"""Shared pytest fixtures."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from yello.core.models import Level, Orderbook
from yello.core.money import D


def make_book(
    venue: str,
    market_id: str,
    *,
    bids: list[tuple[str, str]],
    asks: list[tuple[str, str]],
) -> Orderbook:
    return Orderbook(
        venue=venue,
        market_id=market_id,
        bids=tuple(Level(price=D(p), size=D(s)) for p, s in bids),
        asks=tuple(Level(price=D(p), size=D(s)) for p, s in asks),
        ts=datetime(2026, 1, 1, tzinfo=UTC),
    )


@pytest.fixture
def book_factory():
    return make_book
