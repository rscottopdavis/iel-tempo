"""UI-independent presentation helpers (no Streamlit import, fully testable).

These functions only format and group what the engine already decided. They never
change eligibility, numbers or approval routing.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from .decision_record import build_decision_record, decision_record_json
from .explain.base import Explanation
from .models import NOT_PERFORMED, EngineResult
from .money import fmt_eur, fmt_pct

HUMAN_REVIEW_STATUS = "Pending authorized human review — no approval has been granted"

# Governance panel groups: (heading, engine check-id prefixes, per-partner check keys)
GOVERNANCE_GROUPS = [
    ("Input validation", ("input.",), ()),
    ("Data integrity", ("data.integrity",), ()),
    ("Partner eligibility", ("eligibility.",), ("active", "verified", "quality")),
    ("Pricing validity", ("rates.",), ("rate_validity", "rate_conflict", "rate_cost")),
    ("Capacity assessment", (), ("capacity",)),
    ("Financial calculation", ("financials.", "ranking."), ()),
    ("Policy routing", ("approval.", "policy."), ()),
]


def opportunity_fingerprint(inputs: dict, as_of: date) -> str:
    """Stable identifier of the current inputs. A change means previous selections are stale."""
    payload = json.dumps({**{k: str(v) for k, v in sorted(inputs.items())}, "as_of": as_of.isoformat()},
                         sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


@dataclass
class GovernanceRow:
    group: str
    item: str
    outcome: str
    detail: str


def governance_rows(result: EngineResult) -> list[GovernanceRow]:
    """Flatten engine checks and per-partner checks into panel rows. Outcomes are copied
    verbatim from the engine; a check with no engine record is shown as not_performed."""
    rows: list[GovernanceRow] = []
    for heading, prefixes, partner_keys in GOVERNANCE_GROUPS:
        group_rows = [GovernanceRow(heading, c.description, c.outcome, c.detail)
                      for c in result.checks if prefixes and c.check_id.startswith(prefixes)]
        for ev in result.partner_evaluations:
            for key in partner_keys:
                outcome = ev.checks.get(key, NOT_PERFORMED)
                reason = "; ".join(r.message for r in ev.exclusion_reasons if _reason_matches(r.code, key))
                group_rows.append(GovernanceRow(heading, f"{ev.partner_id} · {key.replace('_', ' ')}", outcome, reason))
        if not group_rows:
            group_rows.append(GovernanceRow(heading, heading, NOT_PERFORMED, "Not run for this request"))
        rows += group_rows
    return rows


_REASON_KEYS = {
    "active": {"inactive"}, "verified": {"unverified"}, "quality": {"quality_below_minimum"},
    "capacity": {"insufficient_capacity"}, "rate_conflict": {"conflicting_active_rates"},
    "rate_cost": {"invalid_rate_record"},
    "rate_validity": {"rate_expired", "rate_not_yet_valid", "rate_not_valid", "no_rate_for_service"},
}


def _reason_matches(code: str, key: str) -> bool:
    return code in _REASON_KEYS.get(key, set())


def governance_metadata(result: EngineResult, explanation: Explanation) -> dict[str, str]:
    return {
        "Policy identifier": result.policy_version,
        "Applicable as-of date": result.as_of.isoformat(),
        "Data snapshot": result.data_snapshot["snapshot_id"],
        **{f"Snapshot · {k}": f"sha256:{v[:16]}" for k, v in result.data_snapshot["files"].items()},
        "Explanation mode": f"{explanation.mode} — {explanation.label}",
        "Engine": result.engine_version,
        "Human review status": HUMAN_REVIEW_STATUS,
        "Review-ready": "Yes" if result.review_ready else "No — " + "; ".join(result.review_blockers),
    }


@dataclass
class DecisionSummary:
    available: bool
    text: str | None
    blockers: list[str]


def decision_summary(result: EngineResult, explanation: Explanation, ai_review=None) -> DecisionSummary:
    """Copyable draft decision summary. Withheld until the engine says the record is review-ready.

    Same rules as the decision memo: no AI free text; only Chord-worded labels of validated controlled
    actions and engine-recalculated hypothetical prices from a usable (non-rejected) AI response."""
    if not result.review_ready:
        return DecisionSummary(False, None, list(result.review_blockers))
    s = result.selected_scenario
    d = result.default_recommendation
    f, a = s.financials, s.approval
    vi = result.validated_input
    lines = [
        "CHORD DRAFT DECISION SUMMARY (synthetic data — Common Chord Global)",
        f"Status: {HUMAN_REVIEW_STATUS}",
        f"As-of date: {result.as_of.isoformat()} | Policy: {result.policy_version} | "
        f"Data snapshot: {result.data_snapshot['snapshot_id']}",
        "",
        f"Opportunity: {vi.service_id} in {vi.country_code}, {vi.monthly_hours} service hours/month at "
        f"EUR {vi.customer_price_per_hour_eur}/h"
        + (f" | Customer: {result.customer['customer_id']} ({result.customer['name']})" if result.customer else ""),
        f"System recommendation: {d.partner_id} {d.partner_name} (quality {d.quality_score}, rate {d.rate_id})",
    ]
    h = result.human_selection
    if h and h.differs_from_default:
        lines.append(f"Human selection: {s.partner_id} {s.partner_name} (quality {s.quality_score}, rate {s.rate_id})")
        lines.append(f"Selection rationale: {h.rationale}")
    else:
        lines.append("Selected partner: system recommendation")
    lines += [
        "",
        f"Monthly revenue: {fmt_eur(f.revenue_eur)}",
        f"Direct cost: {fmt_eur(f.direct_cost_eur)}",
        f"Gross profit: {fmt_eur(f.gross_profit_eur)}",
        f"Gross margin: {fmt_pct(f.margin_pct_exact)} (display rounded; policy compared on exact value)",
        f"Required review: {a.label}",
    ]
    if a.below_target_warning:
        lines.append("Warning: margin below company target")
    if a.break_even_warning:
        lines.append("WARNING: BREAK-EVEN — zero gross profit")
    if a.loss_warning:
        lines.append("WARNING: LOSS-MAKING DEAL")
        lines.append(f"Business justification: {result.business_justification}")
    if a.finance_input_recommended:
        lines.append("Finance input recommended")
    scenarios = ai_review.hypothetical_scenarios() if ai_review is not None else []
    if scenarios:
        lines += ["", "Hypothetical price scenarios (AI-proposed prices, engine-recalculated; not agreed):"]
        lines += [f"- {s['partner_id']} at EUR {s['price_per_hour_eur']}/h: gross profit EUR {s['gross_profit_eur']}"
                  f"/month, margin {fmt_pct(Decimal(s['margin_pct']))}, {s['approval']}" for s in scenarios]
    actions = ai_review.advisory_actions() if ai_review is not None else []
    if actions:
        lines += ["", "Advisory actions (controlled labels validated by Chord; advisory only):"]
        lines += [f"- {a.label}" + (f" ({', '.join(a.partner_ids)})" if a.partner_ids else "") for a in actions]
    lines += ["", f"Explanation: {explanation.label}", explanation.text]
    return DecisionSummary(True, "\n".join(lines), [])


def decision_record_download(result: EngineResult, explanation: Explanation,
                             generated_at: datetime | None = None, ai_review=None) -> tuple[str, str]:
    """Return (filename, json_text) for the current decision record."""
    record = build_decision_record(result, explanation, generated_at, ai_review)
    vi = result.validated_input
    stem = f"{vi.country_code}_{vi.service_id}" if vi else "blocked"
    return f"chord_decision_{stem}_{record['generated_at'][:19].replace(':', '')}.json", decision_record_json(record)


def exact_margin_text(margin) -> str:
    """Show the unrounded margin used for policy comparisons (10 dp, ellipsis if longer)."""
    q = margin.quantize(Decimal("1E-10"))
    text = f"{q.normalize():f}" if q == margin else f"{q:f}…"
    return text + "%"
