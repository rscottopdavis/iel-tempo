"""Partner eligibility screening.

Every partner in the target market is evaluated against every rule, so the
exclusion list is complete (a partner that is both unverified and over capacity
shows both reasons). Rate handling:
  * a rate applies only if valid_from <= as_of <= valid_to (inclusive);
  * more than one applicable rate for the same partner/service is a conflict:
    the partner is blocked and flagged — the engine never picks one silently;
  * a rate with an invalid cost or dates blocks the partner.
"""

from __future__ import annotations

from datetime import date

from .data_loader import Dataset, Partner, Rate
from .models import FAILED, NOT_PERFORMED, PASSED, Issue, PartnerEvaluation, ValidatedInput
from .policy import Policy


def _rate_relevant_bad(rate: Rate, as_of: date) -> bool:
    """A flawed rate matters if its dates are unknown/inverted or it covers the as-of date."""
    if rate.valid_from is None or rate.valid_to is None or rate.valid_from > rate.valid_to:
        return True
    return rate.is_valid_on(as_of)


def evaluate_partner(partner: Partner, service_id: str, hours: int, dataset: Dataset,
                     policy: Policy) -> tuple[PartnerEvaluation, list[str]]:
    as_of = policy.as_of
    reasons: list[Issue] = []
    warnings: list[str] = []
    checks: dict[str, str] = {}
    pref = f"partners.csv:{partner.partner_id}"

    if policy.require_active:
        checks["active"] = PASSED if partner.active else FAILED
        if not partner.active:
            reasons.append(Issue("inactive", "Partner is not active", source_ids=[pref]))
    if policy.require_verified:
        checks["verified"] = PASSED if partner.verified else FAILED
        if not partner.verified:
            reasons.append(Issue("unverified", "Partner is not verified", source_ids=[pref]))

    checks["quality"] = PASSED if partner.quality_score >= policy.min_quality else FAILED
    if partner.quality_score < policy.min_quality:
        reasons.append(Issue("quality_below_minimum",
                             f"Quality {partner.quality_score} is below minimum {policy.min_quality}",
                             source_ids=[pref]))

    checks["capacity"] = PASSED if partner.monthly_capacity_hours >= hours else FAILED
    if partner.monthly_capacity_hours < hours:
        reasons.append(Issue("insufficient_capacity",
                             f"Capacity {partner.monthly_capacity_hours} h is below requested {hours} h",
                             source_ids=[pref]))

    candidates = [r for r in dataset.rates if r.partner_id == partner.partner_id and r.service_id == service_id]
    good = [r for r in candidates if not r.issues]
    bad = [r for r in candidates if r.issues and _rate_relevant_bad(r, as_of)]
    applicable = [r for r in good if r.is_valid_on(as_of)]
    applicable_any = applicable + [r for r in bad if r.is_valid_on(as_of)]

    rate_id = None
    cost = None
    if not candidates:
        checks["rate_validity"] = FAILED
        checks["rate_conflict"] = NOT_PERFORMED
        checks["rate_cost"] = NOT_PERFORMED
        reasons.append(Issue("no_rate_for_service", f"No rate for service {service_id}", source_ids=[pref]))
    else:
        rate_ids = [f"rates.csv:{r.rate_id}" for r in candidates]

        # Conflict check: more than one rate applies on the as-of date.
        if len(applicable_any) > 1:
            ids = ", ".join(r.rate_id for r in applicable_any)
            checks["rate_conflict"] = FAILED
            reasons.append(Issue("conflicting_active_rates",
                                 f"{len(applicable_any)} active rates for {service_id} ({ids}); "
                                 "blocked until Partner Management resolves the conflict",
                                 source_ids=[f"rates.csv:{r.rate_id}" for r in applicable_any]))
            warnings.append(f"Rate conflict: {partner.partner_id} has {len(applicable_any)} active "
                            f"{service_id} rates ({ids}). Partner blocked; no automatic resolution applied.")
        else:
            checks["rate_conflict"] = PASSED

        # Record-quality check.
        if bad:
            checks["rate_cost"] = FAILED
            for r in bad:
                reasons.append(Issue("invalid_rate_record", f"Rate {r.rate_id} is invalid: {'; '.join(r.issues)}",
                                     source_ids=[f"rates.csv:{r.rate_id}"]))
        else:
            checks["rate_cost"] = PASSED if applicable else NOT_PERFORMED

        # Validity window check.
        if applicable_any:
            checks["rate_validity"] = PASSED
        else:
            checks["rate_validity"] = FAILED
            expired = [r for r in good if r.valid_to < as_of]
            future = [r for r in good if r.valid_from > as_of]
            if expired and not future:
                latest = max(expired, key=lambda r: r.valid_to)
                reasons.append(Issue("rate_expired",
                                     f"Rate {latest.rate_id} expired {latest.valid_to.isoformat()} "
                                     f"(as-of {as_of.isoformat()})", source_ids=rate_ids))
                warnings.append(f"Expired rate: {partner.partner_id} {service_id} rate {latest.rate_id} "
                                f"expired {latest.valid_to.isoformat()}; partner excluded.")
            elif future:
                first = min(future, key=lambda r: r.valid_from)
                reasons.append(Issue("rate_not_yet_valid",
                                     f"Rate {first.rate_id} only valid from {first.valid_from.isoformat()}",
                                     source_ids=rate_ids))
            elif not bad:
                reasons.append(Issue("rate_not_valid", "No rate valid on the as-of date", source_ids=rate_ids))

        if len(applicable) == 1 and len(applicable_any) == 1:
            rate_id = applicable[0].rate_id
            cost = applicable[0].cost_per_hour_eur

    evaluation = PartnerEvaluation(
        partner_id=partner.partner_id,
        partner_name=partner.name,
        country_code=partner.country_code,
        quality_score=partner.quality_score,
        verified=partner.verified,
        active=partner.active,
        monthly_capacity_hours=partner.monthly_capacity_hours,
        rate_id=rate_id,
        cost_per_hour_eur=cost,
        candidate_rate_ids=[r.rate_id for r in candidates],
        checks=checks,
        exclusion_reasons=reasons,
    )
    return evaluation, warnings


def screen_partners(inp: ValidatedInput, dataset: Dataset, policy: Policy):
    """Evaluate all partners in the target market. Returns (evaluations, warnings)."""
    evaluations: list[PartnerEvaluation] = []
    warnings: list[str] = []
    for partner in sorted(dataset.partners.values(), key=lambda p: p.partner_id):
        if partner.country_code != inp.country_code:
            continue
        ev, w = evaluate_partner(partner, inp.service_id, inp.monthly_hours, dataset, policy)
        evaluations.append(ev)
        warnings.extend(w)
    return evaluations, warnings


def rank_eligible(evaluations: list[PartnerEvaluation]) -> list[PartnerEvaluation]:
    """Strict quality-first ranking: quality desc, cost asc, partner ID asc."""
    eligible = [e for e in evaluations if e.eligible]
    return sorted(eligible, key=lambda e: (-e.quality_score, e.cost_per_hour_eur, e.partner_id))
