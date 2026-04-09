"""Typed read/write helpers over the SQLite schema.

Intentionally thin: no ORM, just focused functions the rest of the codebase
can call. All writes serialize through a single connection held by the
runtime loop.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal

from yello.core.models import Balance, Fill, Opportunity, Position
from yello.core.money import D


def _ts_ms(ts: datetime) -> int:
    return int(ts.timestamp() * 1000)


# ---------- opportunities ----------

def insert_opportunity(conn: sqlite3.Connection, opp: Opportunity) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO opportunities
          (id, pair_id, ts, net_edge, size, expected_pnl, payload_json)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            opp.id,
            opp.pair_id,
            _ts_ms(opp.ts),
            float(opp.net_edge),
            float(opp.size_base),
            float(opp.expected_pnl),
            json.dumps(opp.to_payload()),
        ),
    )


def recent_opportunities(
    conn: sqlite3.Connection, since_ms: int, limit: int = 500
) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM opportunities WHERE ts >= ? ORDER BY ts DESC LIMIT ?",
        (since_ms, limit),
    ).fetchall()
    return [dict(r) for r in rows]


# ---------- fills ----------

def insert_fill(conn: sqlite3.Connection, fill: Fill) -> None:
    conn.execute(
        """
        INSERT INTO fills (opportunity_id, venue, market_id, side, price, size, fee, ts)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            fill.opportunity_id,
            fill.venue,
            fill.market_id,
            str(fill.side),
            float(fill.price),
            float(fill.size),
            float(fill.fee),
            _ts_ms(fill.ts),
        ),
    )


def fills_since(conn: sqlite3.Connection, since_ms: int) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM fills WHERE ts >= ? ORDER BY ts ASC", (since_ms,)
    ).fetchall()
    return [dict(r) for r in rows]


# ---------- balances ----------

def upsert_balance(conn: sqlite3.Connection, bal: Balance) -> None:
    conn.execute(
        """
        INSERT INTO balances (venue, asset, amount) VALUES (?, ?, ?)
        ON CONFLICT(venue, asset) DO UPDATE SET amount = excluded.amount
        """,
        (bal.venue, bal.asset, float(bal.amount)),
    )


def get_balances(conn: sqlite3.Connection) -> list[Balance]:
    rows = conn.execute("SELECT * FROM balances ORDER BY venue, asset").fetchall()
    return [Balance(venue=r["venue"], asset=r["asset"], amount=D(r["amount"])) for r in rows]


def adjust_balance(
    conn: sqlite3.Connection, venue: str, asset: str, delta: Decimal
) -> None:
    row = conn.execute(
        "SELECT amount FROM balances WHERE venue = ? AND asset = ?", (venue, asset)
    ).fetchone()
    current = D(row["amount"]) if row else D(0)
    new = current + delta
    upsert_balance(conn, Balance(venue=venue, asset=asset, amount=new))


# ---------- positions ----------

def upsert_position(conn: sqlite3.Connection, pos: Position) -> None:
    conn.execute(
        """
        INSERT INTO positions (venue, market_id, side, size, avg_price, opened_ts)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(venue, market_id, side) DO UPDATE SET
          size = excluded.size,
          avg_price = excluded.avg_price,
          opened_ts = excluded.opened_ts
        """,
        (
            pos.venue,
            pos.market_id,
            str(pos.side),
            float(pos.size),
            float(pos.avg_price),
            _ts_ms(pos.opened_ts),
        ),
    )


def open_positions(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM positions WHERE size > 0 ORDER BY venue, market_id"
    ).fetchall()
    return [dict(r) for r in rows]


# ---------- skipped opportunities (diagnostic) ----------

def insert_skipped(
    conn: sqlite3.Connection, ts: datetime, pair_id: str, reason: str, detail: str = ""
) -> None:
    conn.execute(
        "INSERT INTO skipped_opportunities (ts, pair_id, reason, detail) VALUES (?, ?, ?, ?)",
        (_ts_ms(ts), pair_id, reason, detail),
    )


def skipped_histogram(conn: sqlite3.Connection, since_ms: int) -> list[tuple[str, int]]:
    rows = conn.execute(
        """
        SELECT reason, COUNT(*) AS n
        FROM skipped_opportunities
        WHERE ts >= ?
        GROUP BY reason
        ORDER BY n DESC
        """,
        (since_ms,),
    ).fetchall()
    return [(r["reason"], r["n"]) for r in rows]


# ---------- pnl ----------

def insert_pnl_snapshot(
    conn: sqlite3.Connection,
    ts: datetime,
    realized: Decimal,
    unrealized: Decimal,
    equity: Decimal,
) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO pnl_snapshots (ts, realized, unrealized, equity) VALUES (?, ?, ?, ?)",
        (_ts_ms(ts), float(realized), float(unrealized), float(equity)),
    )


def latest_pnl(conn: sqlite3.Connection) -> dict | None:
    row = conn.execute(
        "SELECT * FROM pnl_snapshots ORDER BY ts DESC LIMIT 1"
    ).fetchone()
    return dict(row) if row else None


# ---------- risk state ----------

def get_risk_state(conn: sqlite3.Connection, key: str) -> dict | None:
    row = conn.execute("SELECT value_json FROM risk_state WHERE key = ?", (key,)).fetchone()
    if not row:
        return None
    return json.loads(row["value_json"])


def set_risk_state(conn: sqlite3.Connection, key: str, value: dict, ts: datetime) -> None:
    conn.execute(
        """
        INSERT INTO risk_state (key, value_json, updated_ts) VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json,
                                         updated_ts = excluded.updated_ts
        """,
        (key, json.dumps(value), _ts_ms(ts)),
    )


def bulk_insert_fills(conn: sqlite3.Connection, fills: Iterable[Fill]) -> None:
    for f in fills:
        insert_fill(conn, f)
