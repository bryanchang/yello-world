"""Storage layer smoke tests."""

from __future__ import annotations

from datetime import UTC, datetime

from yello.core.models import Balance, Fill, Side
from yello.core.money import D
from yello.storage import repo
from yello.storage.db import connect


def test_connect_creates_schema(tmp_path):
    conn = connect(tmp_path / "test.db")
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    ).fetchall()
    names = {r["name"] for r in rows}
    assert {"fills", "balances", "opportunities", "positions", "markets"} <= names


def test_balance_adjust(tmp_path):
    conn = connect(tmp_path / "test.db")
    repo.upsert_balance(conn, Balance("binance", "USDC", D("1000")))
    repo.adjust_balance(conn, "binance", "USDC", D("-250"))
    bals = repo.get_balances(conn)
    assert len(bals) == 1
    assert bals[0].amount == D("750")


def test_insert_fill_and_query(tmp_path):
    conn = connect(tmp_path / "test.db")
    fill = Fill(
        opportunity_id="opp-1",
        venue="binance",
        market_id="BTC/USDC",
        side=Side.BUY,
        price=D("50000"),
        size=D("0.01"),
        fee=D("0.5"),
        ts=datetime(2026, 1, 1, tzinfo=UTC),
    )
    repo.insert_fill(conn, fill)
    rows = repo.fills_since(conn, 0)
    assert len(rows) == 1
    assert rows[0]["venue"] == "binance"


def test_skipped_histogram(tmp_path):
    conn = connect(tmp_path / "test.db")
    now = datetime(2026, 1, 1, tzinfo=UTC)
    repo.insert_skipped(conn, now, "BTC-USDC", "below_min_edge_bps", "2 bps < 5")
    repo.insert_skipped(conn, now, "BTC-USDC", "below_min_edge_bps", "3 bps < 5")
    repo.insert_skipped(conn, now, "BTC-USDC", "over_max_notional", "")
    hist = repo.skipped_histogram(conn, 0)
    # sorted by count desc
    assert hist[0] == ("below_min_edge_bps", 2)
    assert hist[1] == ("over_max_notional", 1)
