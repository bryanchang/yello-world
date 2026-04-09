"""Load MarketPair objects from YAML + live adapter metadata."""

from __future__ import annotations

from pathlib import Path

import yaml

from yello.core.models import Market, MarketPair, Outcome, VenueKind
from yello.core.money import D
from yello.settings import PairCfg


def build_crypto_pair(cfg: PairCfg) -> MarketPair:
    """Materialize a crypto cross-venue pair from config.

    We synthesize lightweight Market objects here; the adapters will
    refine `tick_size` / `min_notional` when they load markets. The
    strategy only needs `venue` + `market_id` to fetch books.
    """
    legs = tuple(
        Market(
            venue=leg.venue,
            market_id=leg.market,
            kind=VenueKind.CRYPTO_SPOT,
            base=_infer_base(leg.market),
            quote=_infer_quote(leg.market),
        )
        for leg in cfg.legs
    )
    return MarketPair(id=cfg.id, kind=cfg.kind, legs=legs)


def _infer_base(market_id: str) -> str:
    for sep in ("/", "-"):
        if sep in market_id:
            return market_id.split(sep, 1)[0]
    return market_id


def _infer_quote(market_id: str) -> str:
    for sep in ("/", "-"):
        if sep in market_id:
            return market_id.split(sep, 1)[1]
    return ""


def load_prediction_map(path: str | Path) -> list[MarketPair]:
    """Read `config/market_map.yaml` and build MarketPairs for confirmed
    prediction-market pairs. Returns an empty list if the file is empty."""
    p = Path(path)
    if not p.exists():
        return []
    with p.open("r") as f:
        raw = yaml.safe_load(f) or {}
    pairs: list[MarketPair] = []
    for entry in raw.get("pairs") or []:
        legs = []
        for leg in entry.get("legs", []):
            venue = leg["venue"]
            outcome = Outcome(leg.get("outcome", "YES"))
            if venue == "polymarket":
                cid = leg["condition_id"]
                market_id = f"{cid}:{outcome.value}"
                base = cid
            elif venue == "kalshi":
                ticker = leg["ticker"]
                market_id = f"{ticker}:{outcome.value}"
                base = ticker
            else:
                raise ValueError(f"unsupported prediction venue: {venue}")
            legs.append(
                Market(
                    venue=venue,
                    market_id=market_id,
                    kind=VenueKind.PREDICTION_BINARY,
                    base=base,
                    quote="USD",
                    tick_size=D("0.01"),
                    min_notional=D("0.01"),
                    outcome=outcome,
                )
            )
        if len(legs) != 2:
            raise ValueError(f"pair {entry.get('id')} must have exactly 2 legs")
        pairs.append(
            MarketPair(
                id=entry["id"],
                kind=entry.get("kind", "predmkt_same_side"),
                legs=tuple(legs),
            )
        )
    return pairs
