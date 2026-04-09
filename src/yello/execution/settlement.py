"""Prediction-market settlement poller.

Walks open positions and credits realized PnL when the underlying
market resolves. We NEVER simulate resolution probabilistically —
the whole point of paper mode is honest PnL, so we wait for the
venue to report the terminal state.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from loguru import logger

from yello.adapters.base import ExchangeAdapter


@dataclass
class SettlementPoller:
    adapters: dict[str, ExchangeAdapter]
    conn: sqlite3.Connection

    async def poll_once(self) -> int:
        """Check all open prediction positions for resolved status.

        Returns the number of positions settled in this pass. This is
        a stub that logs intent — full integration is scheduled once
        each adapter exposes a `get_market_status` method (planned
        for M3). For M1/M2, prediction fills that use the YES+NO
        structure are already cashed out deterministically at trade
        time inside `PaperExecutor._execute_yes_no`.
        """
        rows = self.conn.execute(
            "SELECT venue, market_id, side, size, avg_price FROM positions WHERE size > 0"
        ).fetchall()
        if not rows:
            return 0
        logger.debug("settlement poller sees {} open positions", len(rows))
        # TODO(M3): fetch venue status and realize PnL on close.
        return 0
