"""Paper-trading executor.

Consumes `Opportunity` objects, walks the referenced live orderbooks
through the slippage simulator, deducts fees, updates simulated
balances, and emits `Fill` records persisted to SQLite.

The key property: the executor *does not invent fills out of thin
air*. It always grounds every fill against the real book that drove
the detection. If the book has moved away, the fill size shrinks or
the opportunity is skipped — that is exactly what we want for honest
paper PnL.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from loguru import logger

from yello.adapters.base import ExchangeAdapter
from yello.core.clock import Clock, WallClock
from yello.core.models import (
    Balance,
    Fill,
    Opportunity,
    Orderbook,
    Side,
)
from yello.core.money import D, ZERO
from yello.execution.fills import walk_book
from yello.storage import repo


@dataclass
class PaperExecutor:
    adapters: dict[str, ExchangeAdapter]
    conn: sqlite3.Connection
    clock: Clock = WallClock()

    async def execute(
        self,
        opp: Opportunity,
        *,
        buy_book: Orderbook,
        sell_book: Orderbook,
    ) -> list[Fill]:
        """Simulate fills for a detected opportunity. Both legs are
        attempted; if either fill is smaller than requested, the
        trade is proportionally downsized so we stay market-neutral.

        For prediction `predmkt_yes_no` opportunities, we still pass
        the two books through as 'buy_book' and 'sell_book' — the
        executor treats both legs as buys against their ask stacks.
        """
        if opp.kind == "predmkt_yes_no":
            return await self._execute_yes_no(opp, yes_book=buy_book, no_book=sell_book)
        return await self._execute_cross(opp, buy_book=buy_book, sell_book=sell_book)

    # ----- crypto_x and predmkt_same_side -----

    async def _execute_cross(
        self, opp: Opportunity, *, buy_book: Orderbook, sell_book: Orderbook
    ) -> list[Fill]:
        buy_sim = walk_book(book=buy_book, side=Side.BUY, size=opp.size_base)
        sell_sim = walk_book(book=sell_book, side=Side.SELL, size=opp.size_base)
        filled = min(buy_sim.filled_size, sell_sim.filled_size)
        if filled <= ZERO:
            logger.debug(
                "paper: skipping opportunity {} — no fillable size on at least one leg",
                opp.id,
            )
            return []
        # Rewalk at the actual achievable size (VWAPs differ slightly).
        buy_sim = walk_book(book=buy_book, side=Side.BUY, size=filled)
        sell_sim = walk_book(book=sell_book, side=Side.SELL, size=filled)
        ts = self.clock.now()

        buy_fees = self.adapters[opp.buy_venue].fee_schedule(opp.buy_market)
        sell_fees = self.adapters[opp.sell_venue].fee_schedule(opp.sell_market)
        buy_fee = buy_fees.fee(price=buy_sim.vwap, size=filled, side=Side.BUY)
        sell_fee = sell_fees.fee(price=sell_sim.vwap, size=filled, side=Side.SELL)

        buy_fill = Fill(
            opportunity_id=opp.id,
            venue=opp.buy_venue,
            market_id=opp.buy_market,
            side=Side.BUY,
            price=buy_sim.vwap,
            size=filled,
            fee=buy_fee,
            ts=ts,
        )
        sell_fill = Fill(
            opportunity_id=opp.id,
            venue=opp.sell_venue,
            market_id=opp.sell_market,
            side=Side.SELL,
            price=sell_sim.vwap,
            size=filled,
            fee=sell_fee,
            ts=ts,
        )
        self._persist_fills([buy_fill, sell_fill])
        self._apply_balance_deltas(buy_fill, sell_fill)
        logger.info(
            "paper fill {}: buy {} {} @ {} | sell {} {} @ {} | gross ${} fees ${}",
            opp.pair_id,
            filled,
            opp.buy_market,
            buy_sim.vwap,
            filled,
            opp.sell_market,
            sell_sim.vwap,
            (sell_sim.vwap - buy_sim.vwap) * filled,
            buy_fee + sell_fee,
        )
        return [buy_fill, sell_fill]

    # ----- predmkt_yes_no -----

    async def _execute_yes_no(
        self, opp: Opportunity, *, yes_book: Orderbook, no_book: Orderbook
    ) -> list[Fill]:
        yes_sim = walk_book(book=yes_book, side=Side.BUY, size=opp.size_base)
        no_sim = walk_book(book=no_book, side=Side.BUY, size=opp.size_base)
        filled = min(yes_sim.filled_size, no_sim.filled_size)
        if filled <= ZERO:
            return []
        yes_sim = walk_book(book=yes_book, side=Side.BUY, size=filled)
        no_sim = walk_book(book=no_book, side=Side.BUY, size=filled)
        ts = self.clock.now()

        yes_fees = self.adapters[opp.buy_venue].fee_schedule(opp.buy_market)
        no_fees = self.adapters[opp.sell_venue].fee_schedule(opp.sell_market)
        yes_fee = yes_fees.fee(price=yes_sim.vwap, size=filled, side=Side.BUY)
        no_fee = no_fees.fee(price=no_sim.vwap, size=filled, side=Side.BUY)

        yes_fill = Fill(
            opportunity_id=opp.id,
            venue=opp.buy_venue,
            market_id=opp.buy_market,
            side=Side.BUY,
            price=yes_sim.vwap,
            size=filled,
            fee=yes_fee,
            ts=ts,
        )
        no_fill = Fill(
            opportunity_id=opp.id,
            venue=opp.sell_venue,
            market_id=opp.sell_market,
            side=Side.BUY,
            price=no_sim.vwap,
            size=filled,
            fee=no_fee,
            ts=ts,
        )
        self._persist_fills([yes_fill, no_fill])
        # For YES+NO, cash out immediately at $1 per pair (deterministic).
        # We model it as: pay (yes_price + no_price + fees), receive $1 at settle.
        # The realized cashflow lives on the YES venue's USD balance for simplicity.
        total_cost = (yes_sim.vwap + no_sim.vwap) * filled + yes_fee + no_fee
        realized = filled * D("1")
        repo.adjust_balance(self.conn, opp.buy_venue, "USD", realized - total_cost)
        logger.info(
            "paper yes/no fill {}: {} contracts, cost ${}, guaranteed ${}",
            opp.pair_id,
            filled,
            total_cost,
            realized,
        )
        return [yes_fill, no_fill]

    # ----- persistence helpers -----

    def _persist_fills(self, fills: list[Fill]) -> None:
        for f in fills:
            repo.insert_fill(self.conn, f)

    def _apply_balance_deltas(self, buy_fill: Fill, sell_fill: Fill) -> None:
        # Buy leg: +base, -(notional + fee) quote
        buy_market = self.adapters[buy_fill.venue]
        sell_market = self.adapters[sell_fill.venue]
        # Infer base/quote from market_id. Simple heuristic works for our
        # crypto pairs; for richer cases, consult the adapter's cache.
        base_b, quote_b = _split_market_id(buy_fill.market_id)
        base_s, quote_s = _split_market_id(sell_fill.market_id)
        repo.adjust_balance(self.conn, buy_fill.venue, base_b, buy_fill.size)
        repo.adjust_balance(
            self.conn, buy_fill.venue, quote_b, -(buy_fill.notional + buy_fill.fee)
        )
        repo.adjust_balance(self.conn, sell_fill.venue, base_s, -sell_fill.size)
        repo.adjust_balance(
            self.conn, sell_fill.venue, quote_s, sell_fill.notional - sell_fill.fee
        )
        _ = buy_market, sell_market  # kept for future per-market metadata lookups


def _split_market_id(market_id: str) -> tuple[str, str]:
    """Best-effort base/quote split for crypto market ids."""
    for sep in ("/", "-"):
        if sep in market_id:
            base, _, quote = market_id.partition(sep)
            return base, quote
    return market_id, "USD"


def seed_paper_balances(
    conn: sqlite3.Connection, *, venues: list[str], amount_usd: Decimal
) -> None:
    """Give each venue a starting USD/USDC balance so paper fills have
    something to draw against."""
    ts = datetime.utcnow()  # not used but makes intent clear
    _ = ts
    for venue in venues:
        for asset in ("USD", "USDC"):
            existing = conn.execute(
                "SELECT amount FROM balances WHERE venue = ? AND asset = ?",
                (venue, asset),
            ).fetchone()
            if existing is None:
                repo.upsert_balance(
                    conn, Balance(venue=venue, asset=asset, amount=amount_usd)
                )
