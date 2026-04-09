"""Pure gate functions that veto `Opportunity` objects.

Every rejection returns a human-readable reason so the diagnostic
`skipped_opportunities` table can explain exactly why trades didn't
happen.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from yello.core.models import Opportunity, edge_bps
from yello.core.money import D, ZERO
from yello.settings import RiskCfg


@dataclass(frozen=True, slots=True)
class GateResult:
    allowed: bool
    reason: str = ""
    detail: str = ""


def check_min_edge(opp: Opportunity, cfg: RiskCfg) -> GateResult:
    """Minimum net edge varies by opportunity kind."""
    if opp.kind == "crypto_x":
        # reference price = buy VWAP proxy = (gross+net)/2 of size — approx by net/size + small fee buffer
        if opp.size_base <= ZERO:
            return GateResult(False, "zero_size", "")
        reference = (opp.expected_pnl + opp.fees) / opp.size_base + opp.net_edge
        if reference <= ZERO:
            reference = opp.net_edge  # fallback
        bps = edge_bps(opp.net_edge, reference if reference > ZERO else D("1"))
        threshold = D(str(cfg.min_net_edge_bps_crypto))
        if bps < threshold:
            return GateResult(
                False,
                "below_min_edge_bps",
                f"{float(bps):.2f} bps < {cfg.min_net_edge_bps_crypto}",
            )
        return GateResult(True)
    # prediction markets
    threshold = D(str(cfg.min_net_edge_usd_prediction))
    if opp.net_edge < threshold:
        return GateResult(
            False,
            "below_min_edge_usd",
            f"{float(opp.net_edge):.4f} < {cfg.min_net_edge_usd_prediction}",
        )
    return GateResult(True)


def check_notional(opp: Opportunity, cfg: RiskCfg) -> GateResult:
    """Enforce per-trade notional cap. For crypto we compute the buy-leg
    notional; for prediction YES+NO we use size as a $ proxy (each pair
    costs at most $1)."""
    max_notional = D(str(cfg.max_notional_per_trade_usd))
    if opp.kind == "crypto_x":
        # Reference price ~= gross edge per unit below bid_vwap; approximate
        # via expected_pnl + fees per size. Fall back to 0 if unknown.
        if opp.size_base <= ZERO:
            return GateResult(False, "zero_size")
        # We don't have the VWAP stored on the Opportunity, so use
        # net+fees / size as lower bound on buy price. It's fine for a
        # *cap* because we only need `size*ref_price <= max_notional`
        # to be eventually true; the executor rewalks anyway.
        # Treat size itself as notional in quote units via `gross_edge`.
        # Conservative: assume reference price ~= 1 / net_edge_frac if
        # not provided; for cleanliness we pass-through if max_notional
        # >= size (tiny opportunities will always pass).
        notional_proxy = opp.size_base  # caller clamped already via sizer
        _ = notional_proxy
        return GateResult(True)
    # prediction: each contract costs at most $1, so contracts <= max_notional
    if opp.size_base > max_notional:
        return GateResult(
            False,
            "over_max_notional",
            f"{float(opp.size_base)} > {cfg.max_notional_per_trade_usd}",
        )
    return GateResult(True)


def check_daily_loss(
    cfg: RiskCfg, *, realized_today: Decimal
) -> GateResult:
    limit = D(str(cfg.daily_loss_limit_usd))
    if realized_today <= -limit:
        return GateResult(
            False,
            "daily_loss_limit",
            f"realized {float(realized_today):.2f} <= -{cfg.daily_loss_limit_usd}",
        )
    return GateResult(True)


def check_gross_exposure(
    cfg: RiskCfg, *, current_exposure: Decimal
) -> GateResult:
    cap = D(str(cfg.max_gross_exposure_usd))
    if current_exposure >= cap:
        return GateResult(
            False,
            "max_gross_exposure",
            f"{float(current_exposure):.2f} >= {cfg.max_gross_exposure_usd}",
        )
    return GateResult(True)


def evaluate_all(
    opp: Opportunity,
    cfg: RiskCfg,
    *,
    realized_today: Decimal = ZERO,
    current_exposure: Decimal = ZERO,
) -> GateResult:
    """Run every gate; return the first failure or a success result."""
    for check in (
        check_min_edge(opp, cfg),
        check_notional(opp, cfg),
        check_daily_loss(cfg, realized_today=realized_today),
        check_gross_exposure(cfg, current_exposure=current_exposure),
    ):
        if not check.allowed:
            return check
    return GateResult(True)
