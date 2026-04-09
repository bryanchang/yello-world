"""Rich-formatted CLI output for `yello pnl`."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

from rich.console import Console
from rich.table import Table

from yello.pnl.ledger import summarize
from yello.storage import repo


def print_pnl(conn: sqlite3.Connection, *, since: timedelta = timedelta(days=1)) -> None:
    console = Console()
    now = datetime.now(UTC)
    since_ms = int((now - since).timestamp() * 1000)

    summary = summarize(conn)

    s_table = Table(title=f"PnL (since {since})", show_header=True)
    s_table.add_column("Metric", style="bold")
    s_table.add_column("USD", justify="right")
    s_table.add_row("Realized", f"{float(summary.realized):+.2f}")
    s_table.add_row("Unrealized", f"{float(summary.unrealized):+.2f}")
    s_table.add_row("Equity", f"{float(summary.equity):.2f}")
    console.print(s_table)

    # Balances
    bals = repo.get_balances(conn)
    if bals:
        b_table = Table(title="Balances")
        b_table.add_column("Venue")
        b_table.add_column("Asset")
        b_table.add_column("Amount", justify="right")
        for b in bals:
            b_table.add_row(b.venue, b.asset, f"{float(b.amount):.6f}")
        console.print(b_table)

    # Fill activity
    fills = repo.fills_since(conn, since_ms)
    if fills:
        f_table = Table(title=f"Fills ({len(fills)})")
        for col in ("ts", "venue", "market_id", "side", "price", "size", "fee"):
            f_table.add_column(col)
        for f in fills[-20:]:
            f_table.add_row(
                datetime.fromtimestamp(f["ts"] / 1000, UTC).strftime("%H:%M:%S"),
                f["venue"],
                f["market_id"],
                f["side"],
                f"{f['price']:.4f}",
                f"{f['size']:.6f}",
                f"{f['fee']:.4f}",
            )
        console.print(f_table)
    else:
        console.print("[dim]no fills in window[/dim]")

    # Skipped histogram
    skipped = repo.skipped_histogram(conn, since_ms)
    if skipped:
        sk_table = Table(title="Skipped opportunities (why we didn't trade)")
        sk_table.add_column("Reason")
        sk_table.add_column("Count", justify="right")
        for reason, n in skipped:
            sk_table.add_row(reason, str(n))
        console.print(sk_table)
