"""Deterministic (rule-based) explanation built only from verified engine facts.

Every statement is derived from the EngineResult; no number is computed here that
the engine did not compute. This is scripted logic, not generative AI.
"""

from __future__ import annotations

from ..money import fmt_eur as _eur, fmt_pct as _pct

from ..models import EngineResult
from .base import MODE_DETERMINISTIC, Explanation

LABEL = "Rule-based explanation — no live AI"

SECTION_ORDER = ("Recommendation", "Commercial implications", "Risks", "Trade-offs", "Next actions")




class DeterministicExplainer:
    mode = MODE_DETERMINISTIC

    def explain(self, result: EngineResult) -> Explanation:
        sections: dict[str, list[str]] = {k: [] for k in SECTION_ORDER}
        ids: list[str] = []

        if result.blocked:
            rec = sections["Recommendation"]
            rec.append("No quote can be produced: " + ", ".join(r.replace("_", " ") for r in result.block_reasons) + ".")
            for e in result.errors:
                rec.append(e.message)
            for p in result.excluded_partners:
                ids.append(p.partner_id)
                sections["Risks"].append(f"{p.partner_id} excluded: " + "; ".join(r.message for r in p.exclusion_reasons))
            if "no_eligible_partner" in result.block_reasons:
                sections["Commercial implications"].append(
                    "The opportunity cannot be served from the current partner network under current policy.")
                sections["Next actions"] += [
                    "Ask Partner Management whether expired rates can be renewed or new partners verified.",
                    "Do not promise delivery or price to the customer until an eligible partner exists.",
                ]
            else:
                sections["Next actions"].append("Correct the highlighted inputs and re-run the assessment.")
            return self._finish(sections, ids)

        default = result.default_recommendation
        chosen = result.selected_scenario
        policy_target = None
        for r in default.approval.reasons:
            if "target" in r:
                policy_target = r
        d = default.financials
        ids += [default.partner_id, default.rate_id]

        rec = sections["Recommendation"]
        rec.append(f"System recommendation: {default.partner_id} ({default.partner_name}), quality "
                   f"{default.quality_score}, rate {default.rate_id} at {_eur(d.cost_per_hour_eur)}/h — "
                   "highest-quality eligible partner under the quality-first policy.")
        h = result.human_selection
        if h is not None:
            if not h.accepted:
                rec.append(f"Human selection {h.partner_id} rejected: {h.error}.")
            elif h.differs_from_default:
                rec.append(f"Human selection: {h.partner_id}"
                           + (f" — rationale: “{h.rationale}”." if h.rationale else " — rationale not yet provided."))

        if chosen is not None:
            f, a = chosen.financials, chosen.approval
            imp = sections["Commercial implications"]
            imp.append(f"For {chosen.partner_id}: monthly revenue {_eur(f.revenue_eur)}, direct cost "
                       f"{_eur(f.direct_cost_eur)}, gross profit {_eur(f.gross_profit_eur)}, "
                       f"gross margin {_pct(f.margin_pct_exact)}.")
            imp.append(f"Required approval: {a.label}.")
            if a.below_target_warning and policy_target:
                imp.append(policy_target + ".")
            elif not a.below_target_warning:
                imp.append("Margin meets or exceeds the company target.")

            risks = sections["Risks"]
            if a.loss_warning:
                risks.append(f"Loss-making: the deal loses {_eur(-f.gross_profit_eur)} per month at this price.")
            if a.break_even_warning:
                risks.append("Break-even: the deal produces no gross profit to cover overheads.")
            if a.level == "executive" and not a.loss_warning and not a.break_even_warning:
                risks.append("Margin is below the executive threshold; finance input is recommended.")
            ev = next((p for p in result.partner_evaluations if p.partner_id == chosen.partner_id), None)
            if ev is not None:
                headroom = ev.monthly_capacity_hours - f.monthly_hours
                if headroom == 0:
                    risks.append(f"{chosen.partner_id} would be at full capacity ({ev.monthly_capacity_hours} h); "
                                 "no headroom for volume growth.")
            if len(result.eligible_ranked) == 1:
                risks.append("Only one eligible partner: no fallback if delivery issues arise.")
            for p in result.excluded_partners:
                codes = {r.code for r in p.exclusion_reasons}
                if codes & {"conflicting_active_rates", "rate_expired", "invalid_rate_record"}:
                    risks.append(f"{p.partner_id} excluded for rate data issues: "
                                 + "; ".join(r.message for r in p.exclusion_reasons))

            trade = sections["Trade-offs"]
            for alt in result.eligible_ranked[1:]:
                t = alt.tradeoff_vs_default
                ids += [alt.partner_id, alt.rate_id]
                trade.append(f"{alt.partner_id} vs {default.partner_id}: quality {t.quality_delta:+d}, "
                             f"margin {t.margin_pp_delta:+.2f} pp, gross profit {t.gross_profit_delta_eur:+,.2f} EUR/month"
                             + (f", approval {t.approval_level_change}" if t.approval_level_change else
                                ", same approval level") + ".")
            if not trade:
                trade.append("No eligible alternatives to compare.")

            nxt = sections["Next actions"]
            if h is not None and h.accepted and h.differs_from_default and not h.rationale:
                nxt.append("Record a rationale for choosing an alternative to the system recommendation.")
            if a.business_justification_required and not result.business_justification:
                nxt.append("Provide an explicit business justification for the loss before submitting for review.")
            if a.below_target_warning and not a.loss_warning:
                nxt.append("Consider whether the price can move toward the target margin before review.")
            nxt.append(f"Submit to {a.label.lower()} — the engine does not grant approval.")
        else:
            sections["Next actions"].append("Select an eligible partner to complete the assessment.")
        return self._finish(sections, ids)

    def _finish(self, sections, ids) -> Explanation:
        sections = {k: v for k, v in sections.items() if v}
        lines = []
        for k, v in sections.items():
            lines.append(f"{k}:")
            lines += [f"- {x}" for x in v]
        lines.append("No approval has been granted; authorized human review is required.")
        return Explanation(self.mode, LABEL, False, "\n".join(lines), None, ids, sections)
