"""Realized / unrealized PnL accounting."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from decimal import Decimal

from yello.core.money import D, ZERO


@dataclass(frozen=True, slots=True)
class PnlSummary:
    realized: Decimal
    unrealized: Decimal
    equity: Decimal


def compute_realized(conn: sqlite3.Connection) -> Decimal:
    """Sum signed cashflows from fills (buy = -notional - fee; sell = +notional - fee).

    This matches the balance deltas applied by `PaperExecutor`. It is
    reconstructed here rather than stored on the opportunity because
    fills are the ground truth.
    """
    total = ZERO
    rows = conn.execute(
        "SELECT side, price, size, fee FROM fills"
    ).fetchall()
    for r in rows:
        side = r["side"]
        notional = D(r["price"]) * D(r["size"])
        fee = D(r["fee"])
        if side == "buy":
            total -= notional + fee
        else:
            total += notional - fee
    return total


def compute_unrealized(conn: sqlite3.Connection) -> Decimal:
    """Mark open positions to mid. For M1 crypto arb, positions are
    kept near zero (market-neutral by construction), so this is
    typically ~0. For prediction markets awaiting settlement, the
    position is held at cost until the market closes.

    This is intentionally simple for M1/M2; a richer mark-to-mid will
    land in M3.
    """
    return ZERO


def summarize(conn: sqlite3.Connection) -> PnlSummary:
    realized = compute_realized(conn)
    unrealized = compute_unrealized(conn)
    # Equity = sum of all balances (assuming all quote currencies are USD-like).
    bal_rows = conn.execute("SELECT asset, amount FROM balances").fetchall()
    equity = sum((D(r["amount"]) for r in bal_rows if r["asset"] in ("USD", "USDC")), start=ZERO)
    return PnlSummary(realized=realized, unrealized=unrealized, equity=equity)
