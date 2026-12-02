"""Structured result types returned by the engine.

Every result can be converted to plain JSON-safe dicts (Decimals become strings so
no precision is lost). These structures feed the future Decision Intelligence &
Governance panel and the decision record.
"""

from __future__ import annotations

import dataclasses
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal

# Outcomes a governance check may have. "passed" is only used when the check ran.
PASSED, FAILED, WARNING, NOT_PERFORMED, NOT_APPLICABLE = (
    "passed", "failed", "warning", "not_performed", "not_applicable")

STATUS_BLOCKED = "blocked"
STATUS_PENDING_REVIEW = "recommendation_pending_human_review"


@dataclass
class Check:
    check_id: str
    description: str
    outcome: str
    detail: str = ""
    source_ids: list[str] = dataclasses.field(default_factory=list)


@dataclass
class Issue:
    code: str
    message: str
    field: str | None = None
    source_ids: list[str] = dataclasses.field(default_factory=list)


@dataclass
class ValidatedInput:
    country_code: str
    service_id: str
    monthly_hours: int
    customer_price_per_hour_eur: Decimal
    customer_id: str | None = None


@dataclass
class PartnerEvaluation:
    partner_id: str
    partner_name: str
    country_code: str
    quality_score: int
    verified: bool
    active: bool
    monthly_capacity_hours: int
    rate_id: str | None
    cost_per_hour_eur: Decimal | None
    candidate_rate_ids: list[str]
    checks: dict[str, str]
    exclusion_reasons: list[Issue]

    @property
    def eligible(self) -> bool:
        return not self.exclusion_reasons


@dataclass
class Financials:
    monthly_hours: int
    price_per_hour_eur: Decimal
    cost_per_hour_eur: Decimal
    revenue_eur: Decimal
    direct_cost_eur: Decimal
    gross_profit_eur: Decimal
    margin_pct_exact: Decimal
    margin_pct_display: Decimal


@dataclass
class ApprovalDecision:
    level: str                  # "sales" | "finance" | "executive"
    label: str
    reasons: list[str]
    below_target_warning: bool
    loss_warning: bool
    business_justification_required: bool
    finance_input_recommended: bool
    break_even_warning: bool = False
    status: str = "pending_human_review"   # never "approved" — engine cannot grant approval


@dataclass
class Tradeoff:
    versus_partner_id: str
    quality_delta: int
    cost_per_hour_delta_eur: Decimal
    gross_profit_delta_eur: Decimal
    margin_pp_delta: Decimal
    approval_level_change: str | None


@dataclass
class PartnerScenario:
    rank: int
    partner_id: str
    partner_name: str
    quality_score: int
    rate_id: str
    financials: Financials
    approval: ApprovalDecision
    tradeoff_vs_default: Tradeoff | None = None


@dataclass
class HumanSelection:
    partner_id: str
    rationale: str | None
    differs_from_default: bool
    accepted: bool
    error: str | None = None


@dataclass
class EngineResult:
    engine_version: str
    status: str
    request: dict
    validated_input: ValidatedInput | None
    as_of: date
    policy_version: str
    data_snapshot: dict
    block_reasons: list[str]
    errors: list[Issue]
    warnings: list[str]
    checks: list[Check]
    partner_evaluations: list[PartnerEvaluation]
    eligible_ranked: list[PartnerScenario]
    default_recommendation: PartnerScenario | None
    human_selection: HumanSelection | None
    selected_scenario: PartnerScenario | None
    business_justification: str | None
    review_ready: bool
    review_blockers: list[str]
    customer: dict | None

    @property
    def blocked(self) -> bool:
        return self.status == STATUS_BLOCKED

    @property
    def excluded_partners(self) -> list[PartnerEvaluation]:
        return [p for p in self.partner_evaluations if not p.eligible]

    def to_dict(self) -> dict:
        d = to_jsonable(asdict(self))
        d["excluded_partner_ids"] = [p.partner_id for p in self.excluded_partners]
        return d


def to_jsonable(obj):
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, date):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {k: to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_jsonable(v) for v in obj]
    return obj
