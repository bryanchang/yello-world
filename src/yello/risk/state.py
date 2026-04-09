"""Persistent risk state — daily realized PnL and kill-switch flags."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from yello.core.money import D, ZERO
from yello.storage import repo


@dataclass
class RiskState:
    realized_today: Decimal = ZERO
    kill_switch: bool = False
    last_reset_day: str = ""

    @classmethod
    def load(cls, conn: sqlite3.Connection) -> "RiskState":
        raw = repo.get_risk_state(conn, "daily") or {}
        today = datetime.now(UTC).date().isoformat()
        if raw.get("last_reset_day") != today:
            return cls(realized_today=ZERO, kill_switch=False, last_reset_day=today)
        return cls(
            realized_today=D(raw.get("realized_today", "0")),
            kill_switch=bool(raw.get("kill_switch", False)),
            last_reset_day=raw.get("last_reset_day", today),
        )

    def save(self, conn: sqlite3.Connection) -> None:
        repo.set_risk_state(
            conn,
            "daily",
            {
                "realized_today": str(self.realized_today),
                "kill_switch": self.kill_switch,
                "last_reset_day": self.last_reset_day,
            },
            datetime.now(UTC),
        )

    def add_realized(self, delta: Decimal) -> None:
        self.realized_today += delta
