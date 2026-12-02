"""Deterministic routing: an accepted Chord decision record -> simulated internal task specifications.

Routing uses only Chord's authoritative fields (status, required_approval, block_reasons, partners_excluded,
selected_scenario). AI advisory content is never used. Ownership follows the Harmony proposal and the handbook's
commercial operating model; the review level itself always comes from Chord.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .intake import STATUS_BLOCKED, STATUS_PENDING

REVIEW_OWNER = {"sales": "Sales", "finance": "Finance", "executive": "Executive leadership"}


@dataclass(frozen=True)
class TaskSpec:
    action: str                 # stable action code, part of the idempotency key
    owner: str                  # accountable function (proposed, Harmony)
    kind: str                   # "review" | "remediation" | "follow_up" | "correction"
    title: str
    reason: str
    depends_on: str | None = None   # action code this task waits for
    details: dict = field(default_factory=dict)


def _money(v) -> str:
    return f"EUR {v}" if v is not None else "n/a"


def route(record: dict) -> list[TaskSpec]:
    status = record["status"]
    opp = (record.get("opportunity") or {}).get("validated") or (record.get("opportunity") or {}).get("request") or {}
    where = f"{opp.get('country_code', '?')} · {opp.get('service_id', '?')} · {opp.get('monthly_hours', '?')} h/month"

    if status == STATUS_PENDING:
        appr, sel, fin = record["required_approval"], record["selected_scenario"], record["selected_scenario"]["financials"]
        level = appr["level"]
        hs = record.get("human_selection")
        sel_note = (f"human-selected alternative {sel['partner_id']} (evaluated in Chord)" if hs
                    else f"system recommendation {sel['partner_id']}")
        tasks = [TaskSpec(
            action=f"review:{level}", owner=REVIEW_OWNER[level], kind="review",
            title=f"{appr['label']} of quote recommendation ({where})",
            reason=(f"Chord routed this quote to {appr['label']}: {sel_note}, margin {fin['margin_pct_display']}%, "
                    f"gross profit {_money(fin['gross_profit_eur'])}/month. Decision stays with the human reviewer."),
            details={"partner_id": sel["partner_id"], "margin_pct_exact": fin["margin_pct_exact"],
                     "chord_reasons": appr["reasons"], "below_target_warning": appr["below_target_warning"],
                     "loss_warning": appr["loss_warning"],
                     "business_justification_required": appr["business_justification_required"],
                     "review_ready": record["review_ready"], "review_blockers": record["review_blockers"]})]
        if not record["review_ready"]:
            tasks.append(TaskSpec(
                action="complete_review_inputs", owner="Sales", kind="correction",
                title="Complete missing review inputs in Chord",
                reason="Chord reports the decision is not review-ready: " + "; ".join(record["review_blockers"]),
                details={"review_blockers": record["review_blockers"]}))
        tasks.append(TaskSpec(
            action="hold_customer_communication", owner="Sales", kind="follow_up",
            title="Hold customer commitment until the human review is recorded",
            reason="No price or delivery may be promised before the required human review (Chord policy: human "
                   "review always required, no external sending)."))
        return tasks

    if status == STATUS_BLOCKED:
        reasons = record["block_reasons"]
        tasks: list[TaskSpec] = []
        if "no_eligible_partner" in reasons:
            excluded = [{"partner_id": p["partner_id"],
                         "reasons": [r.get("message") or r.get("code") for r in p.get("reasons", [])]}
                        for p in record.get("partners_excluded", [])]
            tasks.append(TaskSpec(
                action="remediate_partner_eligibility", owner="Partner Management", kind="remediation",
                title=f"Remediate partner eligibility ({where})",
                reason="Chord blocked the quote: no eligible partner. No quote review is created; remediation must "
                       "happen first and the opportunity must be re-run in Chord.",
                details={"excluded_partners": excluded}))
            tasks.append(TaskSpec(
                action="confirm_feasibility_after_remediation", owner="Operations", kind="follow_up",
                title="Confirm service feasibility once an eligible partner exists",
                reason="Feasibility can only be assessed after remediation and a fresh Chord evaluation.",
                depends_on="remediate_partner_eligibility"))
        if "data_integrity" in reasons:
            tasks.append(TaskSpec(
                action="investigate_data_integrity", owner="Business Technology", kind="remediation",
                title="Investigate Chord source-data integrity failure",
                reason="Chord blocked evaluation because source data failed integrity checks.",
                details={"errors": record.get("errors", [])}))
        other = [r for r in reasons if r not in ("no_eligible_partner", "data_integrity")]
        if other:
            tasks.append(TaskSpec(
                action="correct_opportunity_request", owner="Sales", kind="correction",
                title="Correct the opportunity request and re-run Chord",
                reason="Chord rejected the request inputs: " + ", ".join(other),
                details={"block_reasons": other, "errors": record.get("errors", [])}))
        tasks.append(TaskSpec(
            action="hold_customer_communication", owner="Sales", kind="follow_up",
            title="Do not promise price or delivery to the customer",
            reason="The opportunity is blocked in Chord; no quote exists."))
        return tasks

    raise ValueError(f"route() called with unsupported status {status!r}")  # intake prevents this
