"""Prediction-market arbitrage math.

Two distinct arbitrage shapes exist for binary YES/NO markets:

1. **Cross-side arb** (`predmkt_yes_no`): buy YES on venue A and NO on
   venue B (or vice versa). If `ask(YES@A) + ask(NO@B) < 1 - fees`,
   the combined position pays $1 at resolution regardless of outcome,
   locking in the difference as profit.

2. **Same-side arb** (`predmkt_same_side`): the same outcome is
   cheaper on one venue than on another. Buy YES on the cheap side,
   sell YES on the expensive side. Requires both venues to list the
   *same* event (confirmed via `market_map.yaml`).

Both are walked level-by-level so we never claim fills we can't get.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from yello.core.fees import FeeSchedule
from yello.core.models import Orderbook, Side
from yello.core.money import ONE, ZERO


@dataclass(frozen=True, slots=True)
class PredictionEdge:
    total_contracts: Decimal    # pairs of YES+NO (or matched same-side contracts)
    gross_pnl: Decimal          # in $ ($1 payout per contract minus cost, for yes_no)
    fees: Decimal
    net_pnl: Decimal
    leg_a_vwap: Decimal
    leg_b_vwap: Decimal

    @property
    def per_contract_net_edge(self) -> Decimal:
        if self.total_contracts == ZERO:
            return ZERO
        return self.net_pnl / self.total_contracts


def walk_cross_side(
    *,
    yes_book: Orderbook,
    yes_fees: FeeSchedule,
    no_book: Orderbook,
    no_fees: FeeSchedule,
    max_contracts: Decimal | None = None,
) -> PredictionEdge:
    """Buy YES and NO from their ask stacks; profit when combined cost
    is below $1 net of fees.

    `yes_book` may come from venue A and `no_book` from venue B (or
    both the same venue — the math doesn't care). We walk the two ask
    stacks in lockstep since we need matched contracts (one YES + one
    NO together).
    """
    total = ZERO
    gross = ZERO
    fees = ZERO
    yes_notional = ZERO
    no_notional = ZERO

    yes_it = iter(yes_book.asks)
    no_it = iter(no_book.asks)
    cur_y = next(yes_it, None)
    cur_n = next(no_it, None)
    y_remain = cur_y.size if cur_y else ZERO
    n_remain = cur_n.size if cur_n else ZERO

    while cur_y is not None and cur_n is not None:
        incremental = min(y_remain, n_remain)
        if max_contracts is not None:
            remaining = max_contracts - total
            if remaining <= ZERO:
                break
            incremental = min(incremental, remaining)
        if incremental <= ZERO:
            break

        combined_cost_per = cur_y.price + cur_n.price
        if combined_cost_per >= ONE:
            break  # no gross edge on this increment

        gross_inc = (ONE - combined_cost_per) * incremental
        y_fee = yes_fees.fee(price=cur_y.price, size=incremental, side=Side.BUY)
        n_fee = no_fees.fee(price=cur_n.price, size=incremental, side=Side.BUY)
        fees_inc = y_fee + n_fee
        net_inc = gross_inc - fees_inc
        if net_inc <= ZERO:
            break

        total += incremental
        gross += gross_inc
        fees += fees_inc
        yes_notional += cur_y.price * incremental
        no_notional += cur_n.price * incremental

        y_remain -= incremental
        n_remain -= incremental
        if y_remain <= ZERO:
            cur_y = next(yes_it, None)
            y_remain = cur_y.size if cur_y else ZERO
        if n_remain <= ZERO:
            cur_n = next(no_it, None)
            n_remain = cur_n.size if cur_n else ZERO

    y_vwap = (yes_notional / total) if total > ZERO else ZERO
    n_vwap = (no_notional / total) if total > ZERO else ZERO
    return PredictionEdge(
        total_contracts=total,
        gross_pnl=gross,
        fees=fees,
        net_pnl=gross - fees,
        leg_a_vwap=y_vwap,
        leg_b_vwap=n_vwap,
    )


def walk_same_side(
    *,
    cheap_book: Orderbook,       # we BUY asks here
    cheap_fees: FeeSchedule,
    rich_book: Orderbook,        # we SELL against bids here
    rich_fees: FeeSchedule,
    max_contracts: Decimal | None = None,
) -> PredictionEdge:
    """Classic cross-venue arb on the YES (or NO) side of the same event."""
    total = ZERO
    gross = ZERO
    fees = ZERO
    buy_notional = ZERO
    sell_notional = ZERO

    asks = iter(cheap_book.asks)
    bids = iter(rich_book.bids)
    cur_a = next(asks, None)
    cur_b = next(bids, None)
    a_remain = cur_a.size if cur_a else ZERO
    b_remain = cur_b.size if cur_b else ZERO

    while cur_a is not None and cur_b is not None:
        if cur_b.price <= cur_a.price:
            break
        incremental = min(a_remain, b_remain)
        if max_contracts is not None:
            remaining = max_contracts - total
            if remaining <= ZERO:
                break
            incremental = min(incremental, remaining)
        if incremental <= ZERO:
            break

        gross_inc = (cur_b.price - cur_a.price) * incremental
        buy_fee = cheap_fees.fee(price=cur_a.price, size=incremental, side=Side.BUY)
        sell_fee = rich_fees.fee(price=cur_b.price, size=incremental, side=Side.SELL)
        fees_inc = buy_fee + sell_fee
        net_inc = gross_inc - fees_inc
        if net_inc <= ZERO:
            break

        total += incremental
        gross += gross_inc
        fees += fees_inc
        buy_notional += cur_a.price * incremental
        sell_notional += cur_b.price * incremental

        a_remain -= incremental
        b_remain -= incremental
        if a_remain <= ZERO:
            cur_a = next(asks, None)
            a_remain = cur_a.size if cur_a else ZERO
        if b_remain <= ZERO:
            cur_b = next(bids, None)
            b_remain = cur_b.size if cur_b else ZERO

    buy_vwap = (buy_notional / total) if total > ZERO else ZERO
    sell_vwap = (sell_notional / total) if total > ZERO else ZERO
    return PredictionEdge(
        total_contracts=total,
        gross_pnl=gross,
        fees=fees,
        net_pnl=gross - fees,
        leg_a_vwap=buy_vwap,
        leg_b_vwap=sell_vwap,
    )
