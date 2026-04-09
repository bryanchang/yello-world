"""Mockable time source so tests can control 'now'."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime: ...
    def monotonic_ms(self) -> int: ...


class WallClock:
    def now(self) -> datetime:
        return datetime.now(UTC)

    def monotonic_ms(self) -> int:
        return int(time.monotonic() * 1000)


class FakeClock:
    """Deterministic clock for tests. Advance manually with `tick_ms`."""

    def __init__(self, start: datetime | None = None) -> None:
        self._now = start or datetime(2026, 1, 1, tzinfo=UTC)
        self._mono_ms = 0

    def now(self) -> datetime:
        return self._now

    def monotonic_ms(self) -> int:
        return self._mono_ms

    def tick_ms(self, ms: int) -> None:
        from datetime import timedelta

        self._mono_ms += ms
        self._now = self._now + timedelta(milliseconds=ms)
