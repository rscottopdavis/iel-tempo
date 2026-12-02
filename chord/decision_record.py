"""Decision record — the organizational-memory unit for one quote decision.

A plain, JSON-serialisable dict (no database). Schema version is recorded so
future stores can migrate old records. See docs/architecture.md for field meanings.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone

from .explain.base import Explanation
from .models import EngineResult, to_jsonable

SCHEMA_VERSION = "chord.decision_record/0.2"
# 0.2 (Stage 4): AI material moved out of the primary record. The primary record may carry only Chord-worded
# labels of validated controlled actions and engine-recalculated hypothetical prices (from a non-rejected AI
# response). Everything else from the AI lives under "ai_diagnostic_evaluation" (diagnostic only).


def build_decision_record(result: EngineResult, explanation: Explanation | None = None,
                          generated_at: datetime | None = None, ai_review=None) -> dict:
    """ai_review: an AIReview (chord.ai_exchange) or None."""
    generated_at = generated_at or datetime.now(timezone.utc)
    d = result.to_dict()
    selected = d["selected_scenario"]
    record = {
        "schema_version": SCHEMA_VERSION,
        "engine_version": result.engine_version,
        "generated_at": generated_at.isoformat(),
        "as_of": d["as_of"],
        "policy_version": result.policy_version,
        "data_snapshot": result.data_snapshot,
        "opportunity": {"request": d["request"], "validated": d["validated_input"], "customer": d["customer"]},
        "status": result.status,
        "block_reasons": d["block_reasons"],
        "errors": d["errors"],
        "warnings": d["warnings"],
        "partners_evaluated": [p.partner_id for p in result.partner_evaluations],
        "partners_eligible": [s.partner_id for s in result.eligible_ranked],
        "partners_excluded": [
            {"partner_id": p.partner_id, "reasons": to_jsonable([asdict(r) for r in p.exclusion_reasons])}
            for p in result.excluded_partners],
        "default_recommendation": d["default_recommendation"],
        "alternatives": d["eligible_ranked"][1:],
        "human_selection": d["human_selection"],
        "selected_scenario": selected,
        "financials": selected["financials"] if selected else None,
        "required_approval": selected["approval"] if selected else None,
        "business_justification": result.business_justification,
        "review_ready": result.review_ready,
        "review_blockers": result.review_blockers,
        "governance_checks": d["checks"],
        "explanation": to_jsonable(asdict(explanation)) if explanation else None,
        "validated_advisory_actions": [
            {"action": a.action, "label": a.label, "partner_ids": a.partner_ids}
            for a in (ai_review.advisory_actions() if ai_review is not None else [])],
        "hypothetical_price_scenarios": ai_review.hypothetical_scenarios() if ai_review is not None else [],
        # Diagnostic only — never commercial guidance. Includes unverified AI text for non-stale responses.
        "ai_diagnostic_evaluation": ai_review.to_record() if ai_review is not None else None,
    }
    return record


def decision_record_json(record: dict) -> str:
    return json.dumps(record, indent=2, ensure_ascii=False)
