"""Crypto symbol normalization across venues.

Canonical form is a `(base, quote)` tuple (e.g. `("BTC", "USDC")`). We
map each canonical pair to venue-native market_ids. USDT vs USD is
exposed separately because they are not the same asset (basis risk).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CanonicalSymbol:
    base: str
    quote: str


# Hand-curated mapping. New pairs are added here as needed.
_VENUE_FORMATS: dict[str, callable] = {
    "binance": lambda base, quote: f"{base}/{quote}",
    "coinbase": lambda base, quote: f"{base}-{quote}",
}


def to_venue_symbol(venue: str, sym: CanonicalSymbol) -> str:
    fmt = _VENUE_FORMATS.get(venue)
    if fmt is None:
        raise ValueError(f"no crypto symbol format for venue {venue}")
    return fmt(sym.base, sym.quote)


def from_venue_symbol(venue: str, market_id: str) -> CanonicalSymbol:
    if venue == "binance":
        base, _, quote = market_id.partition("/")
    elif venue == "coinbase":
        base, _, quote = market_id.partition("-")
    else:
        raise ValueError(f"no crypto symbol parser for venue {venue}")
    if not base or not quote:
        raise ValueError(f"bad symbol for {venue}: {market_id}")
    return CanonicalSymbol(base=base, quote=quote)


def equivalent(a: CanonicalSymbol, b: CanonicalSymbol) -> bool:
    """Strict equality. USDT != USD on purpose — basis risk is real."""
    return a == b
