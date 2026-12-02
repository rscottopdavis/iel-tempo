"""Deterministic negotiation price points.

For the selected partner, compute the lowest whole-cent price that reaches each policy
threshold, then VERIFY every point by running it through the engine. Nothing here is
an estimate: each row carries the engine's own figures and approval route.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal
from typing import Callable

from .models import ApprovalDecision, EngineResult, Financials
from .money import CENT
from .policy import Policy

ANNUAL_FACTOR = 12
ANNUAL_LABEL = "Projected annual (×12, assumes constant volume and rates)"


def min_price_for_margin(cost_per_hour: Decimal, margin_pct: Decimal) -> Decimal:
    """Lowest price (rounded UP to the cent) whose margin is >= margin_pct."""
    if margin_pct >= 100:
        raise ValueError("margin must be below 100%")
    exact = cost_per_hour * Decimal(100) / (Decimal(100) - margin_pct)
    return exact.quantize(CENT, rounding=ROUND_CEILING)


@dataclass
class PricePoint:
    label: str
    price_per_hour_eur: Decimal
    financials: Financials
    approval: ApprovalDecision
    price_change_eur: Decimal          # vs current price, per hour
    profit_change_eur: Decimal         # vs current, per month
    annual_profit_change_eur: Decimal  # projection
    verified: bool                     # engine margin meets the stated threshold
    is_current: bool = False


def negotiation_points(result: EngineResult, policy: Policy,
                       evaluate_at_price: Callable[[Decimal], EngineResult]) -> list[PricePoint]:
    """Price points for result.selected_scenario. evaluate_at_price must re-run the
    engine with identical inputs and partner selection, changing only the price."""
    sel = result.selected_scenario
    if result.blocked or sel is None:
        return []
    current = sel.financials
    cost = current.cost_per_hour_eur
    targets = [
        ("Break-even", Decimal(0)),
        (f"Finance review threshold (≥ {policy.executive_below_pct}%)", policy.executive_below_pct),
        (f"Sales review threshold (≥ {policy.finance_below_pct}%)", policy.finance_below_pct),
        (f"Company target (≥ {policy.margin_target_pct}%)", policy.margin_target_pct),
    ]
    points: list[PricePoint] = []
    for label, threshold in targets:
        price = min_price_for_margin(cost, threshold)
        r = evaluate_at_price(price)
        sc = next((s for s in r.eligible_ranked if s.partner_id == sel.partner_id), None)
        if sc is None:
            continue
        f = sc.financials
        points.append(PricePoint(
            label, price, f, sc.approval,
            price - current.price_per_hour_eur,
            f.gross_profit_eur - current.gross_profit_eur,
            (f.gross_profit_eur - current.gross_profit_eur) * ANNUAL_FACTOR,
            verified=f.margin_pct_exact >= threshold))
    points.append(PricePoint("Current proposal", current.price_per_hour_eur, current, sel.approval,
                             Decimal(0), Decimal(0), Decimal(0), True, is_current=True))
    return sorted(points, key=lambda p: (p.price_per_hour_eur, not p.is_current))
