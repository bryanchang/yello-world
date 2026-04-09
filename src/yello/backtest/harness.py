"""Replay-based backtest harness (stub for M3).

Design: read recorded `opportunities` and `fills` rows (or raw book
snapshots, once we start recording them) and re-run the detector +
paper executor against them, producing an equivalent PnL curve.

Not implemented in M1/M2; exposed as a `yello backtest` command that
errors politely until M3.
"""

from __future__ import annotations


def replay(*args, **kwargs) -> None:  # noqa: D401
    raise NotImplementedError("backtest replay lands in M3; record books first")
