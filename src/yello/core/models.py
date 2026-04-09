"""Canonical domain types shared by adapters, strategies, and execution.

All monetary values are Decimal. Orderbooks are normalized so:
  - bids are sorted descending (best first)
  - asks are sorted ascending (best first)
  - prediction-market outcomes are exposed as their own Market, priced 0..1
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Literal

from yello.core.money import ZERO, D


class VenueKind(StrEnum):
    CRYPTO_SPOT = "crypto_spot"
    PREDICTION_BINARY = "prediction_binary"


class Side(StrEnum):
    BUY = "buy"
    SELL = "sell"


class Outcome(StrEnum):
    YES = "YES"
    NO = "NO"


@dataclass(frozen=True, slots=True)
class Market:
    """A tradeable instrument on a single venue.

    For prediction markets, each outcome (YES, NO) is its own Market so the
    book code path is uniform with crypto.
    """

    venue: str
    market_id: str                 # venue-native id, e.g. "BTC/USDC" or a condition_id+outcome
    kind: VenueKind
    base: str                      # "BTC" or event slug for prediction
    quote: str                     # "USDC", "USD", or "USD" for prediction (0..1)
    tick_size: Decimal = D("0.01")
    min_notional: Decimal = D("1")
    outcome: Outcome | None = None  # only set for prediction markets
    metadata: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Level:
    price: Decimal
    size: Decimal  # in base units


@dataclass(frozen=True, slots=True)
class Orderbook:
    venue: str
    market_id: str
    bids: tuple[Level, ...]   # descending
    asks: tuple[Level, ...]   # ascending
    ts: datetime
    seq: int | None = None

    @property
    def best_bid(self) -> Level | None:
        return self.bids[0] if self.bids else None

    @property
    def best_ask(self) -> Level | None:
        return self.asks[0] if self.asks else None

    @property
    def mid(self) -> Decimal | None:
        if self.best_bid and self.best_ask:
            return (self.best_bid.price + self.best_ask.price) / D(2)
        return None

    def hash_snapshot(self) -> str:
        """Stable id of this book state for reproducibility in `Opportunity`."""
        import hashlib

        h = hashlib.sha1()
        h.update(self.venue.encode())
        h.update(self.market_id.encode())
        h.update(str(self.ts.timestamp()).encode())
        for lvl in self.bids[:5]:
            h.update(f"b{lvl.price}:{lvl.size}".encode())
        for lvl in self.asks[:5]:
            h.update(f"a{lvl.price}:{lvl.size}".encode())
        return h.hexdigest()[:12]


@dataclass(frozen=True, slots=True)
class MarketPair:
    """A matched pair of Markets across venues that we consider 'the same'."""

    id: str
    kind: Literal["crypto_x", "predmkt_yes_no", "predmkt_same_side"]
    legs: tuple[Market, ...]   # always 2 legs for arb

    def venue_names(self) -> tuple[str, ...]:
        return tuple(m.venue for m in self.legs)


@dataclass(frozen=True, slots=True)
class Opportunity:
    id: str
    pair_id: str
    kind: Literal["crypto_x", "predmkt_yes_no", "predmkt_same_side"]
    buy_venue: str
    sell_venue: str
    buy_market: str
    sell_market: str
    size_base: Decimal
    gross_edge: Decimal     # per-unit, in quote
    fees: Decimal           # absolute, in quote
    net_edge: Decimal       # per-unit, after fees
    expected_pnl: Decimal   # net_edge * size_base (or size * 1 for prediction)
    ts: datetime
    books_hash: str

    def to_payload(self) -> dict[str, object]:
        return {
            "id": self.id,
            "pair_id": self.pair_id,
            "kind": self.kind,
            "buy_venue": self.buy_venue,
            "sell_venue": self.sell_venue,
            "buy_market": self.buy_market,
            "sell_market": self.sell_market,
            "size_base": str(self.size_base),
            "gross_edge": str(self.gross_edge),
            "fees": str(self.fees),
            "net_edge": str(self.net_edge),
            "expected_pnl": str(self.expected_pnl),
            "ts": self.ts.isoformat(),
            "books_hash": self.books_hash,
        }


@dataclass(frozen=True, slots=True)
class Fill:
    opportunity_id: str
    venue: str
    market_id: str
    side: Side
    price: Decimal          # VWAP of the fill
    size: Decimal           # base units
    fee: Decimal            # absolute, in quote
    ts: datetime

    @property
    def notional(self) -> Decimal:
        return self.price * self.size


@dataclass(frozen=True, slots=True)
class Balance:
    venue: str
    asset: str
    amount: Decimal


@dataclass(frozen=True, slots=True)
class Position:
    """An open position on a single market (used mainly for prediction
    markets awaiting settlement)."""

    venue: str
    market_id: str
    side: Side
    size: Decimal
    avg_price: Decimal
    opened_ts: datetime


def safe_ceil(x: Decimal) -> Decimal:
    """Ceil for Decimal (stdlib `math.ceil` works on Decimal but returns int)."""
    return D(math.ceil(x))


def edge_bps(edge_per_unit: Decimal, reference_price: Decimal) -> Decimal:
    """Convert an absolute edge to basis points against a reference price."""
    if reference_price == ZERO:
        return ZERO
    return (edge_per_unit / reference_price) * D(10_000)
