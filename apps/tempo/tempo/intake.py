"""Intake: validate a Chord decision record before any workflow is created.

Outcomes
- accepted    : structurally valid schema-0.2 record for the current Chord context.
- malformed   : not JSON, not an object, missing/ill-typed required fields, or internally inconsistent.
- unsupported : a well-formed record Tempo must not act on: other schema version, unknown status, unknown review
                level, or any approval state other than "pending_human_review" (Tempo never accepts approvals).
- stale       : valid record produced for a different Chord context (as-of date, policy version or data snapshot).

A *blocked* Chord opportunity is a normal, accepted record (it routes to remediation); it is not "unsupported".
AI material in the record (ai_diagnostic_evaluation, advisory actions, hypothetical prices) is treated as data only:
it is never used for routing and never executed.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass, field

SUPPORTED_SCHEMA = "chord.decision_record/0.2"
STATUS_PENDING = "recommendation_pending_human_review"
STATUS_BLOCKED = "blocked"
KNOWN_STATUSES = {STATUS_PENDING, STATUS_BLOCKED}
REVIEW_LEVELS = {"sales": "Sales review", "finance": "Finance review", "executive": "Executive review"}
PENDING_APPROVAL = "pending_human_review"

ACCEPTED, MALFORMED, UNSUPPORTED, STALE = "accepted", "malformed", "unsupported", "stale"
MAX_BYTES = 200_000

REQUIRED = {  # field -> allowed JSON types
    "schema_version": (str,), "engine_version": (str,), "generated_at": (str,), "as_of": (str,),
    "policy_version": (str,), "data_snapshot": (dict,), "opportunity": (dict,), "status": (str,),
    "block_reasons": (list,), "partners_excluded": (list,), "default_recommendation": (dict, type(None)),
    "human_selection": (dict, type(None)), "selected_scenario": (dict, type(None)),
    "required_approval": (dict, type(None)), "review_ready": (bool,), "review_blockers": (list,),
}


@dataclass(frozen=True)
class ChordContext:
    """The Chord context Tempo is operating against. A record from any other context is stale."""
    as_of: str
    policy_version: str
    data_snapshot_id: str


@dataclass
class IntakeResult:
    outcome: str
    reasons: list[str] = field(default_factory=list)
    record: dict | None = None          # deep copy of the parsed record (the caller's object is never touched)
    decision_key: str | None = None

    @property
    def accepted(self) -> bool:
        return self.outcome == ACCEPTED


def _canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def decision_key(record: dict) -> str:
    """Deterministic identity of one Chord decision: the authoritative decision content and its context.
    generated_at and AI diagnostic material are excluded, so re-exporting the same decision is a duplicate,
    while any change to inputs, selection, routing or context is a new decision."""
    sel = record.get("selected_scenario") or {}
    identity = {
        "schema": record.get("schema_version"), "as_of": record.get("as_of"),
        "policy_version": record.get("policy_version"),
        "data_snapshot": (record.get("data_snapshot") or {}).get("snapshot_id"),
        "opportunity": (record.get("opportunity") or {}).get("validated") or (record.get("opportunity") or {}).get("request"),
        "status": record.get("status"), "block_reasons": record.get("block_reasons"),
        "selected_partner": sel.get("partner_id"),
        "review_level": (record.get("required_approval") or {}).get("level"),
        "human_selection": record.get("human_selection"),
    }
    return "dec-" + hashlib.sha256(_canonical(identity).encode()).hexdigest()[:16]


def opportunity_key(record: dict) -> str:
    opp = record.get("opportunity") or {}
    ident = {"as_of": record.get("as_of"), "request": opp.get("validated") or opp.get("request")}
    return "opp-" + hashlib.sha256(_canonical(ident).encode()).hexdigest()[:12]


def _parse(raw) -> tuple[dict | None, list[str]]:
    if isinstance(raw, dict):
        return copy.deepcopy(raw), []
    if isinstance(raw, (bytes, bytearray)):
        if len(raw) > MAX_BYTES:
            return None, [f"Record larger than {MAX_BYTES} bytes"]
        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError:
            return None, ["Record is not UTF-8 text"]
    if not isinstance(raw, str) or not raw.strip():
        return None, ["Empty or non-text submission"]
    if len(raw) > MAX_BYTES:
        return None, [f"Record larger than {MAX_BYTES} characters"]
    try:
        obj = json.loads(raw, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(f"non-finite {c}")))
    except (ValueError, RecursionError) as exc:
        return None, [f"Not valid JSON: {str(exc)[:120]}"]
    if not isinstance(obj, dict):
        return None, ["Record must be a JSON object"]
    return obj, []


def check_record(raw, context: ChordContext) -> IntakeResult:
    """Validate one submission (JSON text, bytes or dict). Never mutates the caller's object."""
    rec, errs = _parse(raw)
    if rec is None:
        return IntakeResult(MALFORMED, errs)

    if rec.get("schema_version") != SUPPORTED_SCHEMA:
        if isinstance(rec.get("schema_version"), str) and rec["schema_version"].startswith("chord.decision_record/"):
            return IntakeResult(UNSUPPORTED, [f"Schema {rec['schema_version']} is not supported (expected "
                                              f"{SUPPORTED_SCHEMA}); re-export the decision from current Chord"])
        if "schema_version" not in rec:
            return IntakeResult(MALFORMED, ["Missing schema_version: not a Chord decision record"])
        return IntakeResult(UNSUPPORTED, [f"Not a Chord decision record (schema {rec.get('schema_version')!r})"])

    missing = [k for k in REQUIRED if k not in rec]
    wrong = [k for k, t in REQUIRED.items() if k in rec and not isinstance(rec[k], t)]
    if missing or wrong:
        return IntakeResult(MALFORMED, [f"Missing required field: {k}" for k in missing]
                            + [f"Field has wrong type: {k}" for k in wrong])

    status = rec["status"]
    if status not in KNOWN_STATUSES:
        return IntakeResult(UNSUPPORTED, [f"Unknown decision status {status!r}; no workflow is created"])

    reasons: list[str] = []
    approval, sel = rec["required_approval"], rec["selected_scenario"]
    if status == STATUS_PENDING:
        if sel is None or approval is None:
            return IntakeResult(MALFORMED, ["Pending decision without selected scenario or required approval"])
        level, label = approval.get("level"), approval.get("label")
        if level not in REVIEW_LEVELS or REVIEW_LEVELS[level] != label:
            return IntakeResult(UNSUPPORTED, [f"Unknown or inconsistent reviewer {level!r}/{label!r}"])
        if approval.get("status") != PENDING_APPROVAL or (sel.get("approval") or {}).get("status") != PENDING_APPROVAL:
            return IntakeResult(UNSUPPORTED, ["Approval state is not 'pending_human_review'. Tempo does not accept "
                                              "approvals or approval-like transitions from any source"])
        if sel.get("approval") != approval or rec.get("financials") != sel.get("financials"):
            return IntakeResult(MALFORMED, ["required_approval/financials disagree with selected_scenario"])
        if not isinstance(sel.get("partner_id"), str) or sel.get("partner_id") not in (rec.get("partners_eligible") or []):
            return IntakeResult(MALFORMED, ["Selected partner is not among the record's eligible partners"])
        hs = rec["human_selection"]
        if hs is not None and hs.get("partner_id") != sel.get("partner_id"):
            return IntakeResult(MALFORMED, ["Human selection was not evaluated by Chord (selection differs from "
                                            "selected scenario); re-run the selection in Chord"])
        if rec["block_reasons"]:
            return IntakeResult(MALFORMED, ["Pending decision carries block reasons"])
    else:  # blocked
        if sel is not None or approval is not None:
            return IntakeResult(MALFORMED, ["Blocked decision must not carry a selected scenario or approval"])
        if not rec["block_reasons"] or not all(isinstance(r, str) for r in rec["block_reasons"]):
            return IntakeResult(MALFORMED, ["Blocked decision without block reasons"])

    snap = rec["data_snapshot"].get("snapshot_id")
    stale = []
    if rec["as_of"] != context.as_of:
        stale.append(f"as_of {rec['as_of']} differs from current {context.as_of}")
    if rec["policy_version"] != context.policy_version:
        stale.append(f"policy {rec['policy_version']} differs from current {context.policy_version}")
    if snap != context.data_snapshot_id:
        stale.append(f"data snapshot {snap} differs from current {context.data_snapshot_id}")
    if stale:
        return IntakeResult(STALE, stale + ["Re-run the opportunity in Chord and export a fresh decision record"])

    if rec.get("ai_diagnostic_evaluation") is not None:
        reasons.append("AI diagnostic material present; treated as data only and not used for routing")
    return IntakeResult(ACCEPTED, reasons, rec, decision_key(rec))
