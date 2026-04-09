"""Main async runtime loop.

  feeds -> bus -> detector -> risk gates -> paper executor -> sqlite

Each pair has its own detector coroutine that holds the latest book
from each leg and re-evaluates on every update. This is simpler than
joining two streams and is fine for the ~1 Hz update rates we care
about in paper mode.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from loguru import logger

from yello.adapters.base import ExchangeAdapter
from yello.arb.detector import (
    detect_crypto_opportunity,
    detect_prediction_same_side,
    detect_prediction_yes_no,
)
from yello.core.models import MarketPair, Opportunity, Orderbook
from yello.core.money import D
from yello.execution.paper import PaperExecutor, seed_paper_balances
from yello.matching.pairs import build_crypto_pair, load_prediction_map
from yello.risk.limits import evaluate_all
from yello.risk.state import RiskState
from yello.runtime.bus import BookBus
from yello.runtime.feeds import run_feed
from yello.settings import YelloConfig
from yello.storage import repo


class Runtime:
    def __init__(
        self,
        cfg: YelloConfig,
        adapters: dict[str, ExchangeAdapter],
        conn,
    ):
        self.cfg = cfg
        self.adapters = adapters
        self.conn = conn
        self.bus = BookBus()
        self.executor = PaperExecutor(adapters=adapters, conn=conn)
        self._pairs = self._materialize_pairs()
        self._latest_books: dict[tuple[str, str], Orderbook] = {}
        self._cooldown_until: dict[str, datetime] = {}

    def _materialize_pairs(self) -> list[MarketPair]:
        pairs = [build_crypto_pair(p) for p in self.cfg.pairs]
        pairs += load_prediction_map("config/market_map.yaml")
        return pairs

    def _enabled_venues(self) -> list[str]:
        return [name for name, v in self.cfg.venues.items() if v.enabled]

    async def run(self) -> None:
        seed_paper_balances(
            self.conn,
            venues=self._enabled_venues(),
            amount_usd=D(str(self.cfg.risk.max_gross_exposure_usd)),
        )

        tasks: list[asyncio.Task] = []
        for pair in self._pairs:
            for leg in pair.legs:
                adapter = self.adapters.get(leg.venue)
                if adapter is None:
                    logger.warning(
                        "pair {}: adapter {} not built; skipping leg",
                        pair.id,
                        leg.venue,
                    )
                    continue
                tasks.append(
                    asyncio.create_task(
                        run_feed(adapter, leg.market_id, self.bus),
                        name=f"feed:{leg.venue}:{leg.market_id}",
                    )
                )
            tasks.append(
                asyncio.create_task(
                    self._run_pair(pair),
                    name=f"pair:{pair.id}",
                )
            )
        if not tasks:
            logger.warning("no pairs configured; exiting")
            return
        logger.info("runtime: {} tasks spawned", len(tasks))
        try:
            await asyncio.gather(*tasks)
        except asyncio.CancelledError:
            logger.info("runtime: shutdown")
            raise

    async def _run_pair(self, pair: MarketPair) -> None:
        """Consume book updates for this pair's legs and re-run detection."""
        leg_a, leg_b = pair.legs
        sub_a = self.bus.subscribe(leg_a.venue, leg_a.market_id)
        sub_b = self.bus.subscribe(leg_b.venue, leg_b.market_id)

        async def pump(aiter, which: str) -> None:
            async for book in aiter:
                self._latest_books[(book.venue, book.market_id)] = book
                await self._try_detect(pair)

        await asyncio.gather(pump(sub_a, "a"), pump(sub_b, "b"))

    async def _try_detect(self, pair: MarketPair) -> None:
        leg_a, leg_b = pair.legs
        book_a = self._latest_books.get((leg_a.venue, leg_a.market_id))
        book_b = self._latest_books.get((leg_b.venue, leg_b.market_id))
        if book_a is None or book_b is None:
            return

        now = datetime.now(UTC)
        cd = self._cooldown_until.get(pair.id)
        if cd is not None and now < cd:
            return

        opp: Opportunity | None = None
        if pair.kind == "crypto_x":
            opp = detect_crypto_opportunity(
                pair=pair,
                book_a=book_a,
                fees_a=self.adapters[leg_a.venue].fee_schedule(leg_a.market_id),
                book_b=book_b,
                fees_b=self.adapters[leg_b.venue].fee_schedule(leg_b.market_id),
                max_notional_usd=D(str(self.cfg.risk.max_notional_per_trade_usd)),
                book_latency_ms=self.cfg.execution.book_latency_ms,
                walk_fraction_cap=D(str(self.cfg.execution.walk_fraction_cap)),
                min_venue_notional=max(
                    self.adapters[leg_a.venue].min_notional(leg_a.market_id),
                    self.adapters[leg_b.venue].min_notional(leg_b.market_id),
                ),
            )
        elif pair.kind == "predmkt_yes_no":
            opp = detect_prediction_yes_no(
                pair=pair,
                yes_book=book_a,
                yes_fees=self.adapters[leg_a.venue].fee_schedule(leg_a.market_id),
                no_book=book_b,
                no_fees=self.adapters[leg_b.venue].fee_schedule(leg_b.market_id),
                max_notional_usd=D(str(self.cfg.risk.max_notional_per_trade_usd)),
            )
        elif pair.kind == "predmkt_same_side":
            opp = detect_prediction_same_side(
                pair=pair,
                book_a=book_a,
                fees_a=self.adapters[leg_a.venue].fee_schedule(leg_a.market_id),
                book_b=book_b,
                fees_b=self.adapters[leg_b.venue].fee_schedule(leg_b.market_id),
                max_notional_usd=D(str(self.cfg.risk.max_notional_per_trade_usd)),
            )

        if opp is None:
            return

        # Risk gates
        state = RiskState.load(self.conn)
        gate = evaluate_all(
            opp,
            self.cfg.risk,
            realized_today=state.realized_today,
            current_exposure=D("0"),  # naive; M3 will track live
        )
        if not gate.allowed:
            repo.insert_skipped(self.conn, now, pair.id, gate.reason, gate.detail)
            logger.debug(
                "skip {}: {} ({})",
                pair.id,
                gate.reason,
                gate.detail,
            )
            return

        # Persist opportunity, execute, record PnL.
        repo.insert_opportunity(self.conn, opp)
        buy_book = book_a if opp.buy_venue == leg_a.venue else book_b
        sell_book = book_b if opp.sell_venue == leg_b.venue else book_a
        fills = await self.executor.execute(opp, buy_book=buy_book, sell_book=sell_book)
        if fills:
            state.add_realized(opp.expected_pnl)
            state.save(self.conn)

        # Per-pair cooldown
        from datetime import timedelta

        self._cooldown_until[pair.id] = now + timedelta(
            seconds=float(self.cfg.risk.per_pair_cooldown_seconds)
        )
