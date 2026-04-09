"""Yello CLI entry points."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path

import typer
from loguru import logger
from rich.console import Console
from rich.table import Table

from yello.adapters.registry import build_adapter
from yello.arb.detector import detect_crypto_opportunity
from yello.core.money import D
from yello.pnl.reporting import print_pnl
from yello.settings import load_config
from yello.storage.db import connect

app = typer.Typer(no_args_is_help=True, add_completion=False)
console = Console()


def _setup_logging(level: str) -> None:
    logger.remove()
    logger.add(lambda msg: print(msg, end=""), level=level.upper(), colorize=True)


def _build_enabled_adapters(cfg, env) -> dict:
    adapters = {}
    for name, vcfg in cfg.venues.items():
        if not vcfg.enabled:
            continue
        try:
            adapters[name] = build_adapter(name, vcfg, env)
        except Exception as e:  # noqa: BLE001
            logger.warning("failed to build adapter {}: {}", name, e)
    return adapters


@app.command()
def run(
    config: Path = typer.Option(
        None, "--config", "-c", help="Path to yello.yaml"
    ),
) -> None:
    """Start the full paper-trading loop: feeds -> detect -> risk -> execute."""
    cfg, env = load_config(config)
    _setup_logging(cfg.logging.level)
    conn = connect(cfg.storage.db_path)
    adapters = _build_enabled_adapters(cfg, env)

    from yello.runtime.loop import Runtime

    runtime = Runtime(cfg=cfg, adapters=adapters, conn=conn)

    async def main():
        try:
            await runtime.run()
        finally:
            for a in adapters.values():
                await a.close()

    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        console.print("\n[yellow]shutdown requested[/yellow]")


@app.command()
def scan(
    pair: str = typer.Option(..., "--pair", help="Pair id from config, e.g. BTC-USDC"),
    once: bool = typer.Option(True, "--once/--loop"),
    config: Path = typer.Option(None, "--config", "-c"),
) -> None:
    """One-shot detection against live books. Prints the net-of-fees edge
    without executing any fills. Useful to sanity-check thresholds."""
    cfg, env = load_config(config)
    _setup_logging(cfg.logging.level)
    pair_cfg = next((p for p in cfg.pairs if p.id == pair), None)
    if pair_cfg is None:
        console.print(f"[red]pair {pair} not found in config[/red]")
        raise typer.Exit(1)

    adapters = _build_enabled_adapters(cfg, env)

    async def main():
        from yello.matching.pairs import build_crypto_pair

        mp = build_crypto_pair(pair_cfg)
        leg_a, leg_b = mp.legs
        book_a = await adapters[leg_a.venue].get_orderbook(leg_a.market_id)
        book_b = await adapters[leg_b.venue].get_orderbook(leg_b.market_id)

        table = Table(title=f"Top of book for {pair}")
        table.add_column("Venue")
        table.add_column("Best bid", justify="right")
        table.add_column("Best ask", justify="right")
        table.add_column("Mid", justify="right")
        for book in (book_a, book_b):
            bid = book.best_bid.price if book.best_bid else None
            ask = book.best_ask.price if book.best_ask else None
            mid = book.mid
            table.add_row(
                book.venue,
                f"{float(bid):.6f}" if bid else "-",
                f"{float(ask):.6f}" if ask else "-",
                f"{float(mid):.6f}" if mid else "-",
            )
        console.print(table)

        opp = detect_crypto_opportunity(
            pair=mp,
            book_a=book_a,
            fees_a=adapters[leg_a.venue].fee_schedule(leg_a.market_id),
            book_b=book_b,
            fees_b=adapters[leg_b.venue].fee_schedule(leg_b.market_id),
            max_notional_usd=D(str(cfg.risk.max_notional_per_trade_usd)),
            book_latency_ms=cfg.execution.book_latency_ms,
            walk_fraction_cap=D(str(cfg.execution.walk_fraction_cap)),
            min_venue_notional=D("1"),
        )
        if opp is None:
            console.print("[dim]no net-of-fees edge in either direction[/dim]")
        else:
            console.print(
                f"[green]edge:[/green] buy {opp.buy_venue} / sell {opp.sell_venue} "
                f"| size {float(opp.size_base):.6f} "
                f"| net ${float(opp.expected_pnl):+.4f} "
                f"| fees ${float(opp.fees):.4f}"
            )

        for a in adapters.values():
            await a.close()
        _ = once  # loop mode is M3

    asyncio.run(main())


@app.command()
def pnl(
    hours: int = typer.Option(24, "--hours", help="Window in hours"),
    config: Path = typer.Option(None, "--config", "-c"),
) -> None:
    """Print PnL, balances, recent fills, and skipped-opportunity reasons."""
    cfg, _ = load_config(config)
    conn = connect(cfg.storage.db_path)
    print_pnl(conn, since=timedelta(hours=hours))


@app.command()
def doctor(
    config: Path = typer.Option(None, "--config", "-c"),
) -> None:
    """Sanity-check every enabled venue by loading markets from its public endpoint."""
    cfg, env = load_config(config)
    _setup_logging(cfg.logging.level)
    adapters = _build_enabled_adapters(cfg, env)

    async def main():
        table = Table(title="Venue diagnostics")
        table.add_column("Venue")
        table.add_column("Kind")
        table.add_column("Markets")
        table.add_column("Status")
        for name, adapter in adapters.items():
            try:
                markets = await adapter.load_markets()
                table.add_row(name, adapter.kind, str(len(markets)), "[green]ok[/green]")
            except Exception as e:  # noqa: BLE001
                table.add_row(name, adapter.kind, "-", f"[red]{type(e).__name__}: {e}[/red]")
            finally:
                await adapter.close()
        console.print(table)

    asyncio.run(main())


@app.command("markets")
def markets_cmd(
    action: str = typer.Argument("list", help="list | suggest"),
    min_similarity: float = typer.Option(75.0, help="fuzzy match floor for suggest"),
    config: Path = typer.Option(None, "--config", "-c"),
) -> None:
    """Inspect or build market_map.yaml for prediction-market pairs."""
    cfg, env = load_config(config)
    _setup_logging(cfg.logging.level)

    if action == "list":
        from yello.matching.pairs import load_prediction_map

        pairs = load_prediction_map("config/market_map.yaml")
        if not pairs:
            console.print("[dim]no prediction pairs configured[/dim]")
            return
        t = Table(title="Prediction pairs")
        t.add_column("id")
        t.add_column("kind")
        t.add_column("legs")
        for p in pairs:
            t.add_row(
                p.id,
                p.kind,
                ", ".join(f"{leg.venue}:{leg.market_id}" for leg in p.legs),
            )
        console.print(t)
        return

    if action == "suggest":
        from yello.matching.prediction import suggest_pairs

        adapters = _build_enabled_adapters(cfg, env)

        async def main():
            pm = adapters.get("polymarket")
            ks = adapters.get("kalshi")
            if pm is None or ks is None:
                console.print("[red]polymarket and kalshi must both be enabled[/red]")
                return
            # We need the raw /markets dicts for fuzzy matching; the
            # adapter's load_markets returns only normalized Market objects,
            # so we hit the endpoints directly here.
            import httpx

            async with httpx.AsyncClient(timeout=15.0) as http:
                r_pm = await http.get(f"{pm._host}/markets")
                r_ks = await http.get(f"{ks._host}/markets", params={"limit": 200, "status": "open"})
            pm_raw = r_pm.json().get("data", []) if isinstance(r_pm.json(), dict) else r_pm.json()
            ks_raw = r_ks.json().get("markets", [])
            cands = suggest_pairs(pm_raw, ks_raw, min_similarity=min_similarity)
            t = Table(title=f"Candidate pairs (>= {min_similarity}% similarity)")
            t.add_column("sim")
            t.add_column("polymarket question")
            t.add_column("kalshi title")
            t.add_column("gap h")
            for c in cands[:25]:
                t.add_row(
                    f"{c.title_similarity:.1f}",
                    c.polymarket_question[:50],
                    c.kalshi_title[:50],
                    f"{c.time_gap_hours:.1f}" if c.time_gap_hours else "-",
                )
            console.print(t)
            for a in adapters.values():
                await a.close()

        asyncio.run(main())
        return

    console.print(f"[red]unknown action: {action}[/red]")
    raise typer.Exit(1)


if __name__ == "__main__":
    app()
