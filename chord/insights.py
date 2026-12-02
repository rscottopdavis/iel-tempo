"""Stage 3 presentation helpers: decision status, partner comparison and decision memo.

UI-independent and testable. Everything is formatted from engine results; nothing
here decides eligibility, figures or approval.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from .explain.base import Explanation
from .models import EngineResult
from .money import fmt_eur, fmt_pct
from .presentation import HUMAN_REVIEW_STATUS

ANNUAL_FACTOR = 12
ANNUAL_HEADER = "Projected annual (×12)"
ANNUAL_NOTE = "Annual figures are projections assuming constant monthly volume and rates."

_MD_SPECIAL = re.compile(r"([\\`*_{}\[\]()#+\-.!|<>~$:])")


def md_escape(text: str | None) -> str:
    """Escape user- or AI-supplied text before rendering as Markdown (no links, images or HTML)."""
    return _MD_SPECIAL.sub(r"\\\1", text or "")


@dataclass
class StatusItem:
    dimension: str
    label: str
    tone: str      # green | orange | red | gray | blue
    detail: str


def decision_status(result: EngineResult) -> list[StatusItem]:
    """Three separate dimensions: commercial eligibility, margin status, approval authority."""
    sel = result.selected_scenario
    if result.blocked:
        reason = ", ".join(r.replace("_", " ") for r in result.block_reasons)
        return [
            StatusItem("Commercial eligibility", "Blocked", "red",
                       f"No quote can be produced — remediation required ({reason})"),
            StatusItem("Margin status", "Not calculated", "gray", "No eligible partner scenario"),
            StatusItem("Approval authority", "Not applicable", "gray", "Nothing to review until remediated"),
        ]
    if sel is None:
        return [
            StatusItem("Commercial eligibility", "Selection invalid", "red", "; ".join(result.review_blockers)),
            StatusItem("Margin status", "Not calculated", "gray", "Choose an eligible partner"),
            StatusItem("Approval authority", "Not applicable", "gray", ""),
        ]
    a, f = sel.approval, sel.financials
    if a.loss_warning:
        margin = StatusItem("Margin status", "Loss-making", "red",
                            f"{fmt_pct(f.margin_pct_exact)} — business justification required")
    elif a.break_even_warning:
        margin = StatusItem("Margin status", "Break-even", "orange", "0.00% — no gross profit")
    elif a.below_target_warning:
        margin = StatusItem("Margin status", "Below target", "orange", f"{fmt_pct(f.margin_pct_exact)} margin")
    else:
        margin = StatusItem("Margin status", "At or above target", "green", f"{fmt_pct(f.margin_pct_exact)} margin")
    tone = {"sales": "blue", "finance": "orange", "executive": "red"}[a.level]
    ready = "Ready for human review" if result.review_ready else "Not review-ready — action needed"
    return [
        StatusItem("Commercial eligibility", "Eligible for review", "green",
                   f"{len(result.eligible_ranked)} eligible partner(s)"),
        margin,
        StatusItem("Approval authority", a.label, tone, ready),
    ]


@dataclass
class ComparisonRow:
    partner_id: str
    partner_name: str
    role: str
    quality_score: int
    cost_per_hour_eur: Decimal
    gross_profit_eur: Decimal
    margin_pct: Decimal
    approval: str
    quality_delta: int
    profit_delta_eur: Decimal
    margin_pp_delta: Decimal
    annual_profit_delta_eur: Decimal
    approval_change: str


def partner_comparison(result: EngineResult) -> list[ComparisonRow]:
    """Each eligible partner compared with the system recommendation (engine figures only)."""
    d = result.default_recommendation
    if d is None:
        return []
    rows: list[ComparisonRow] = []
    for s in result.eligible_ranked:
        f = s.financials
        profit_delta = f.gross_profit_eur - d.financials.gross_profit_eur
        rows.append(ComparisonRow(
            s.partner_id, s.partner_name, "System recommendation" if s.rank == 1 else f"Alternative {s.rank - 1}",
            s.quality_score, f.cost_per_hour_eur, f.gross_profit_eur, f.margin_pct_exact, s.approval.label,
            s.quality_score - d.quality_score, profit_delta,
            f.margin_pct_exact - d.financials.margin_pct_exact, profit_delta * ANNUAL_FACTOR,
            "—" if s.approval.level == d.approval.level else f"{d.approval.label} → {s.approval.label}"))
    return rows


@dataclass
class DecisionMemo:
    available: bool
    blockers: list[str]
    sections: list[tuple[str, str]]   # (heading, markdown body)


def decision_memo(result: EngineResult, explanation: Explanation, ai_review=None) -> DecisionMemo:
    """Commercial decision memo in Markdown. Withheld until the engine reports review-ready."""
    if not result.review_ready:
        return DecisionMemo(False, list(result.review_blockers), [])
    s, d, vi = result.selected_scenario, result.default_recommendation, result.validated_input
    f, a = s.financials, s.approval
    h = result.human_selection
    human = bool(h and h.differs_from_default)
    sec = explanation.sections

    exec_lines = [
        f"Submit for **{a.label.lower()}** with **{s.partner_id} · {md_escape(s.partner_name)}** at "
        f"EUR {vi.customer_price_per_hour_eur}/h: monthly gross profit **{fmt_eur(f.gross_profit_eur)}**, "
        f"gross margin **{fmt_pct(f.margin_pct_exact)}**."]
    if human:
        exec_lines.append(f"This is a human selection; the system recommendation (quality-first) was {d.partner_id}.")
    if a.loss_warning:
        exec_lines.append("**Loss-making deal** — proceeding relies on the business justification recorded below.")
    elif a.break_even_warning:
        exec_lines.append("**Break-even deal** — no gross profit contribution.")
    elif a.below_target_warning:
        exec_lines.append("Margin is below the company target.")

    customer = (md_escape(f"{result.customer['customer_id']} · {result.customer['name']}")
                if result.customer else "Not specified")
    opp = ("| Item | Detail |\n|---|---|\n"
           f"| Market · service | {vi.country_code} · {vi.service_id} |\n"
           f"| Volume | {vi.monthly_hours} service hours per month |\n"
           f"| Proposed price | EUR {vi.customer_price_per_hour_eur} per hour |\n"
           f"| Customer | {customer} |\n"
           f"| As-of date | {result.as_of.isoformat()} |")
    fin = (f"| Measure | Monthly | {ANNUAL_HEADER} |\n|---|---:|---:|\n"
           f"| Revenue | {fmt_eur(f.revenue_eur)} | {fmt_eur(f.revenue_eur * ANNUAL_FACTOR)} |\n"
           f"| Direct cost | {fmt_eur(f.direct_cost_eur)} | {fmt_eur(f.direct_cost_eur * ANNUAL_FACTOR)} |\n"
           f"| Gross profit | {fmt_eur(f.gross_profit_eur)} | {fmt_eur(f.gross_profit_eur * ANNUAL_FACTOR)} |\n"
           f"| Gross margin | {fmt_pct(f.margin_pct_exact)} | — |\n\n_{ANNUAL_NOTE}_")
    alts = []
    for r in partner_comparison(result):
        if r.partner_id == s.partner_id:
            continue
        alts.append(f"- **{r.partner_id}** ({r.role.lower()}): quality {r.quality_score}, margin "
                    f"{fmt_pct(r.margin_pct)}, {r.approval}. Versus system recommendation: quality "
                    f"{r.quality_delta:+d}, gross profit {r.profit_delta_eur:+,.2f} EUR/month.")
    if result.excluded_partners:
        alts.append("- Excluded: " + "; ".join(
            f"{p.partner_id} ({md_escape(p.exclusion_reasons[0].message)})" for p in result.excluded_partners))
    risks = [f"- {md_escape(x)}" for x in sec.get("Risks", []) + sec.get("Trade-offs", [])]
    nxt = [f"- {md_escape(x)}" for x in sec.get("Next actions", [])]
    # AI content allowed in the primary memo: ONLY Chord-worded labels of validated controlled actions and
    # engine-recalculated hypothetical prices, and only from a usable (non-rejected) response. No AI free text.
    actions = ai_review.advisory_actions() if ai_review is not None else []
    if actions:
        nxt.append("\nAdvisory actions suggested by the imported AI (controlled labels validated by Chord; "
                   "advisory only, not executable):")
        nxt += [f"- {md_escape(a.label)}" + (f" — {', '.join(a.partner_ids)}" if a.partner_ids else "")
                for a in actions]
    scenarios = ai_review.hypothetical_scenarios() if ai_review is not None else []
    approval = [f"**{a.label}** — {HUMAN_REVIEW_STATUS.lower()}."]
    approval += [f"- {md_escape(r)}" for r in a.reasons if "human review" not in r]
    if a.finance_input_recommended:
        approval.append("- Finance input recommended.")
    if human:
        sel_txt = (f"**{s.partner_id}** selected instead of system recommendation **{d.partner_id}**.\n\n"
                   f"Rationale: “{md_escape(h.rationale)}”")
    else:
        sel_txt = f"System recommendation **{d.partner_id}** accepted; no override."
    if result.business_justification:
        sel_txt += f"\n\nBusiness justification for loss: “{md_escape(result.business_justification)}”"

    sections = [
        ("Executive recommendation", "\n\n".join(exec_lines)),
        ("Opportunity details", opp),
        ("Financial assessment", fin),
        ("Alternatives considered", "\n".join(alts) or "No eligible alternatives."),
        ("Risks and trade-offs", "\n".join(risks) or "No specific risks identified by the rules."),
        ("Recommended next actions", "\n".join(nxt)),
        ("Required approval authority", "\n".join(approval)),
        ("Human selection and rationale", sel_txt),
    ]
    if scenarios:
        table = ("_Hypothetical — not agreed with the customer. Prices proposed by the imported AI; every figure "
                 "below was recalculated by Chord's engine._\n\n"
                 "| Partner | Price EUR/h | Gross profit EUR/month | Margin | Required review |\n|---|---:|---:|---:|---|\n"
                 + "\n".join(f"| {s['partner_id']} | {s['price_per_hour_eur']} | {s['gross_profit_eur']} | "
                             f"{fmt_pct(Decimal(s['margin_pct']))} | {s['approval']} |" for s in scenarios))
        sections.insert(3, ("Hypothetical price scenarios (engine-recalculated)", table))
    # Unrestricted AI summaries and commentary are deliberately NOT included (Soundcheck D3). They remain in
    # the AI Insights tab and in the separately labelled diagnostic evaluation record.
    return DecisionMemo(True, [], sections)
