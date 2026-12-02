"""Deterministic financial calculations and approval routing.

Revenue = hours x price; direct cost = hours x partner rate; profit = revenue - cost;
margin = profit / revenue x 100. All arithmetic uses Decimal. Threshold comparisons
are made on exact values by cross-multiplication (profit x 100 vs threshold x revenue),
so a margin of 24.996% is never rounded up into the 25% band.
"""

from __future__ import annotations

from decimal import Decimal, localcontext

from .models import ApprovalDecision, Financials
from .money import round_margin
from .policy import Policy

HUNDRED = Decimal(100)


def calculate(hours: int, price: Decimal, cost_per_hour: Decimal) -> Financials:
    revenue = Decimal(hours) * price
    cost = Decimal(hours) * cost_per_hour
    profit = revenue - cost
    with localcontext() as ctx:
        ctx.prec = 40
        margin = profit * HUNDRED / revenue
    return Financials(
        monthly_hours=hours,
        price_per_hour_eur=price,
        cost_per_hour_eur=cost_per_hour,
        revenue_eur=revenue,
        direct_cost_eur=cost,
        gross_profit_eur=profit,
        margin_pct_exact=margin,
        margin_pct_display=round_margin(margin),
    )


def _margin_below(fin: Financials, threshold_pct: Decimal) -> bool:
    """Exact test of margin < threshold without division or rounding."""
    return fin.gross_profit_eur * HUNDRED < threshold_pct * fin.revenue_eur


def route_approval(fin: Financials, policy: Policy) -> ApprovalDecision:
    reasons: list[str] = []
    loss = fin.gross_profit_eur < 0

    if _margin_below(fin, policy.executive_below_pct):
        level, label = "executive", "Executive review"
        reasons.append(f"Margin below {policy.executive_below_pct}% requires executive review")
    elif _margin_below(fin, policy.finance_below_pct):
        level, label = "finance", "Finance review"
        reasons.append(f"Margin from {policy.executive_below_pct}% to below {policy.finance_below_pct}% "
                       "requires finance review")
    else:
        level, label = "sales", "Sales review"
        reasons.append(f"Margin at or above {policy.finance_below_pct}% requires sales review")

    below_target = _margin_below(fin, policy.margin_target_pct)
    if below_target:
        reasons.append(f"Margin is below the {policy.margin_target_pct}% target")
    break_even = fin.gross_profit_eur == 0
    if loss:
        reasons.append("LOSS: direct cost exceeds revenue; explicit business justification required")
    if break_even:
        reasons.append("BREAK-EVEN: zero gross profit; executive review required")
    if policy.require_human_review:
        reasons.append("All quotes require human review; no approval is granted by the engine")

    return ApprovalDecision(
        level=level,
        label=label,
        reasons=reasons,
        below_target_warning=below_target,
        loss_warning=loss,
        business_justification_required=loss,
        finance_input_recommended=(level == "executive"),
        break_even_warning=break_even,
    )
