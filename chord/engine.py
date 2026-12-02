"""Engine orchestration: validate -> screen -> rank -> calculate -> route -> result.

The engine is pure business logic: no UI, no AI, no network, no file writes.
A human may select an eligible alternative partner; the engine recalculates
financials and approval for that partner and keeps the default recommendation
recorded separately. It never grants approval.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date

from . import ENGINE_VERSION
from .data_loader import Dataset
from .eligibility import rank_eligible, screen_partners
from .financials import calculate, route_approval
from .models import (FAILED, NOT_PERFORMED, PASSED, STATUS_BLOCKED, STATUS_PENDING_REVIEW, WARNING, Check,
                     EngineResult, HumanSelection, Issue, PartnerScenario, Tradeoff)
from .money import round_margin
from .policy import Policy
from .validation import validate_input

DOWNSTREAM_CHECKS = [
    ("eligibility.partner_screening", "Partners screened against eligibility rules"),
    ("rates.conflict_check", "Duplicate active rate conflicts checked"),
    ("ranking.quality_first", "Eligible partners ranked (quality, cost, ID)"),
    ("financials.calculated", "Revenue, cost, profit and margin calculated"),
    ("approval.routing", "Approval route determined from policy thresholds"),
]


def _not_performed(after: str) -> list[Check]:
    return [Check(cid, desc, NOT_PERFORMED, f"Not run: {after}") for cid, desc in DOWNSTREAM_CHECKS]


def _blank(text) -> bool:
    return text is None or not str(text).strip()


def evaluate_opportunity(raw_input: dict, dataset: Dataset, policy: Policy, *,
                         selected_partner_id: str | None = None,
                         selection_rationale: str | None = None,
                         business_justification: str | None = None,
                         as_of: date | None = None) -> EngineResult:
    """Evaluate one opportunity.

    as_of overrides the policy's as-of date for rate validity (the policy file's own
    identifier is unchanged, so the record still shows which policy file applied).
    """
    if as_of is not None and as_of != policy.as_of:
        policy = replace(policy, as_of=as_of)
    request = dict(raw_input or {})
    warnings: list[str] = list(dataset.integrity.warnings)
    checks: list[Check] = [
        Check("policy.loaded", "Commercial policy loaded and validated", PASSED, policy.version,
              [policy.source_path.replace("\\", "/").split("/")[-1]]),
    ]

    def blocked(reasons, errors, validated=None, evaluations=None, customer=None, extra_checks=None):
        return EngineResult(
            engine_version=ENGINE_VERSION, status=STATUS_BLOCKED, request=request, validated_input=validated,
            as_of=policy.as_of, policy_version=policy.version, data_snapshot=dataset.snapshot,
            block_reasons=reasons, errors=errors, warnings=warnings, checks=checks + (extra_checks or []),
            partner_evaluations=evaluations or [], eligible_ranked=[], default_recommendation=None,
            human_selection=None, selected_scenario=None, business_justification=business_justification,
            review_ready=False, review_blockers=[f"Quote blocked: {', '.join(reasons)}"], customer=customer)

    # 1. Data integrity
    if not dataset.integrity.ok:
        checks.append(Check("data.integrity", "Source data integrity validated", FAILED,
                            "; ".join(dataset.integrity.errors)))
        return blocked(["data_integrity"], [Issue("data_integrity", e) for e in dataset.integrity.errors],
                       extra_checks=_not_performed("data integrity failed"))
    checks.append(Check("data.integrity", "Source data integrity validated",
                        WARNING if dataset.integrity.warnings else PASSED,
                        f"{len(dataset.integrity.warnings)} record-level warnings" if dataset.integrity.warnings
                        else "No integrity issues", [dataset.snapshot["snapshot_id"]]))

    # 2. Input validation
    validated, reasons, errors, in_warnings, in_checks = validate_input(raw_input, dataset)
    warnings.extend(in_warnings)
    checks.extend(in_checks)
    if validated is None:
        return blocked(reasons, errors, extra_checks=_not_performed("input validation failed"))

    customer = None
    if validated.customer_id:
        c = dataset.customers[validated.customer_id]
        customer = {"customer_id": c.customer_id, "name": c.name, "segment": c.segment,
                    "home_country": c.home_country, "note": "Display only; does not affect pricing"}

    # 3. Eligibility screening
    evaluations, screen_warnings = screen_partners(validated, dataset, policy)
    warnings.extend(screen_warnings)
    ranked = rank_eligible(evaluations)
    conflicts = [e.partner_id for e in evaluations
                 if any(r.code == "conflicting_active_rates" for r in e.exclusion_reasons)]
    checks.append(Check("eligibility.partner_screening", "Partners screened against eligibility rules",
                        PASSED if ranked else FAILED,
                        f"{len(evaluations)} partners in {validated.country_code} screened; {len(ranked)} eligible",
                        [f"partners.csv:{e.partner_id}" for e in evaluations]))
    checks.append(Check("rates.conflict_check", "Duplicate active rate conflicts checked",
                        WARNING if conflicts else PASSED,
                        f"Conflicts blocked: {', '.join(conflicts)}" if conflicts else "No conflicting active rates"))

    if not ranked:
        return blocked(["no_eligible_partner"],
                       [Issue("no_eligible_partner",
                              f"No eligible partner in {validated.country_code} for {validated.service_id}")],
                       validated, evaluations, customer,
                       [Check(cid, d, NOT_PERFORMED, "Not run: no eligible partner")
                        for cid, d in DOWNSTREAM_CHECKS[2:]])

    # 4. Financials and approval for every eligible partner
    scenarios: list[PartnerScenario] = []
    for i, ev in enumerate(ranked, start=1):
        fin = calculate(validated.monthly_hours, validated.customer_price_per_hour_eur, ev.cost_per_hour_eur)
        scenarios.append(PartnerScenario(i, ev.partner_id, ev.partner_name, ev.quality_score, ev.rate_id,
                                         fin, route_approval(fin, policy)))
    default = scenarios[0]
    for s in scenarios[1:]:
        s.tradeoff_vs_default = Tradeoff(
            versus_partner_id=default.partner_id,
            quality_delta=s.quality_score - default.quality_score,
            cost_per_hour_delta_eur=s.financials.cost_per_hour_eur - default.financials.cost_per_hour_eur,
            gross_profit_delta_eur=s.financials.gross_profit_eur - default.financials.gross_profit_eur,
            margin_pp_delta=round_margin(s.financials.margin_pct_exact - default.financials.margin_pct_exact),
            approval_level_change=(None if s.approval.level == default.approval.level
                                   else f"{default.approval.level} -> {s.approval.level}"),
        )
    checks.append(Check("ranking.quality_first", "Eligible partners ranked (quality, cost, ID)", PASSED,
                        " > ".join(s.partner_id for s in scenarios)))
    checks.append(Check("financials.calculated", "Revenue, cost, profit and margin calculated", PASSED,
                        f"{len(scenarios)} scenario(s) calculated with exact decimals",
                        [f"rates.csv:{s.rate_id}" for s in scenarios]))
    checks.append(Check("approval.routing", "Approval route determined from policy thresholds", PASSED,
                        f"Default: {default.approval.label}", [policy.version]))

    # 5. Optional human selection
    review_blockers: list[str] = []
    human = None
    selected = default
    if selected_partner_id is not None and str(selected_partner_id).strip():
        pid = str(selected_partner_id).strip().upper()
        match = next((s for s in scenarios if s.partner_id == pid), None)
        rationale = None if _blank(selection_rationale) else str(selection_rationale).strip()
        if match is None:
            human = HumanSelection(pid, rationale, True, False,
                                   f"{pid} is not an eligible partner for this opportunity")
            selected = None
            review_blockers.append(human.error)
        else:
            differs = match.partner_id != default.partner_id
            human = HumanSelection(pid, rationale, differs, True)
            selected = match
            if differs and rationale is None:
                review_blockers.append("Rationale required when selecting a partner other than the default")

    # 6. Review readiness (never approval)
    justification = None if _blank(business_justification) else str(business_justification).strip()
    if selected is not None and selected.approval.loss_warning and justification is None:
        review_blockers.append("Negative margin: explicit business justification required before review")

    return EngineResult(
        engine_version=ENGINE_VERSION, status=STATUS_PENDING_REVIEW, request=request, validated_input=validated,
        as_of=policy.as_of, policy_version=policy.version, data_snapshot=dataset.snapshot,
        block_reasons=[], errors=[], warnings=warnings, checks=checks, partner_evaluations=evaluations,
        eligible_ranked=scenarios, default_recommendation=default, human_selection=human,
        selected_scenario=selected, business_justification=justification,
        review_ready=not review_blockers, review_blockers=review_blockers, customer=customer)
