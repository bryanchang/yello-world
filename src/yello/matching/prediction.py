"""Fuzzy title matching for prediction markets.

Used ONLY to *propose* candidate pairs that a human reviews into
`config/market_map.yaml`. Never used for live routing decisions.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

try:
    from rapidfuzz import fuzz
except ImportError:  # pragma: no cover
    fuzz = None


@dataclass(frozen=True, slots=True)
class Candidate:
    polymarket_id: str
    polymarket_question: str
    polymarket_end: str | None
    kalshi_ticker: str
    kalshi_title: str
    kalshi_close: str | None
    title_similarity: float
    time_gap_hours: float | None


def _parse_ts(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        # Kalshi returns RFC3339; Polymarket returns ISO-8601.
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def suggest_pairs(
    polymarket_markets: list[dict],
    kalshi_markets: list[dict],
    *,
    min_similarity: float = 75.0,
    max_time_gap_hours: float | None = 48.0,
) -> list[Candidate]:
    """Score every Polymarket x Kalshi pair by title similarity and
    close-time proximity; return candidates above `min_similarity`.

    Inputs are the raw dicts from the respective /markets endpoints so
    this function stays independent of the adapter layer.
    """
    if fuzz is None:
        raise RuntimeError("rapidfuzz is required for prediction market matching")

    out: list[Candidate] = []
    for pm in polymarket_markets:
        pm_q = (pm.get("question") or "").strip()
        if not pm_q:
            continue
        pm_end = pm.get("end_date_iso")
        pm_end_dt = _parse_ts(pm_end)
        for k in kalshi_markets:
            k_title = (k.get("title") or "").strip()
            if not k_title:
                continue
            k_close = k.get("close_time")
            k_close_dt = _parse_ts(k_close)
            sim = float(fuzz.token_set_ratio(pm_q, k_title))
            if sim < min_similarity:
                continue
            gap_h: float | None = None
            if pm_end_dt and k_close_dt:
                gap_h = abs((pm_end_dt - k_close_dt).total_seconds()) / 3600
                if max_time_gap_hours is not None and gap_h > max_time_gap_hours:
                    continue
            out.append(
                Candidate(
                    polymarket_id=pm.get("condition_id", ""),
                    polymarket_question=pm_q,
                    polymarket_end=pm_end,
                    kalshi_ticker=k.get("ticker", ""),
                    kalshi_title=k_title,
                    kalshi_close=k_close,
                    title_similarity=sim,
                    time_gap_hours=gap_h,
                )
            )
    out.sort(key=lambda c: c.title_similarity, reverse=True)
    return out
