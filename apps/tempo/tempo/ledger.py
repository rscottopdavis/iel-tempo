"""Task ledger, idempotency, simulated transitions and event timeline (in memory; demo only, not durable storage).

Idempotency: a decision is identified by intake.decision_key (authoritative content + context). Each task id is
derived from (decision key, action), so resubmitting the same decision returns the existing tasks and creates none.
A different decision for the same opportunity supersedes the earlier decision's open tasks.

Every timestamp comes from a simulated clock and is labelled simulated. No task can reach an approval state.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone

from .intake import ACCEPTED, ChordContext, check_record, opportunity_key, _canonical
from .routing import TaskSpec, route

SIM_START = datetime(2026, 11, 25, 9, 0, tzinfo=timezone.utc)

# Allowed simulated transitions per task kind. Nothing here records a commercial decision: approvals and quote
# outcomes happen only in Chord, by a human. These sets intentionally contain no approval-like state.
TRANSITIONS = {
    "review":      {"open": {"acknowledged"}, "acknowledged": {"handed_off"}},
    "remediation": {"open": {"acknowledged"}, "acknowledged": {"remediation_reported"}},
    "correction":  {"open": {"acknowledged"}, "acknowledged": {"correction_reported"}},
    "follow_up":   {"open": {"acknowledged"}},
}
PROGRESS_DONE = {"handed_off", "remediation_reported", "correction_reported"}  # releases dependent tasks
TERMINAL = PROGRESS_DONE | {"superseded"}
FORBIDDEN_WORDS = ("approv", "reject", "accept", "won", "lost", "sent", "commit", "quote_issued")
STATUS_MEANING = {
    "waiting": "Waiting for a prerequisite task",
    "open": "Created; awaiting the owner (simulated)",
    "acknowledged": "Owner acknowledged (simulated)",
    "handed_off": "Placed in the human reviewer's queue (simulated); the decision itself is made in Chord",
    "remediation_reported": "Owner reports remediation done (simulated); re-run the opportunity in Chord",
    "correction_reported": "Owner reports the request corrected (simulated); re-run the opportunity in Chord",
    "superseded": "Replaced by a newer Chord decision for the same opportunity",
}


class TransitionRefused(Exception):
    pass


@dataclass
class Task:
    task_id: str
    decision_key: str
    action: str
    kind: str
    owner: str
    title: str
    reason: str
    status: str
    depends_on: str | None
    details: dict
    created_sim: str
    updated_sim: str
    history: list = field(default_factory=list)
    simulated: bool = True


@dataclass
class SubmissionResult:
    outcome: str
    reasons: list[str]
    decision_key: str | None = None
    duplicate: bool = False
    tasks: list[Task] = field(default_factory=list)
    superseded_task_ids: list[str] = field(default_factory=list)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class Ledger:
    def __init__(self, context: ChordContext, sim_start: datetime = SIM_START):
        self.context = context
        self._t = sim_start
        self.tasks: dict[str, Task] = {}
        self.decisions: dict[str, dict] = {}
        self.rejections: list[dict] = []
        self.events: list[dict] = []

    # ------------------------------------------------------------------ clock and events
    def _tick(self) -> str:
        self._t += timedelta(minutes=1)
        return self._t.isoformat().replace("+00:00", "Z")

    def _event(self, kind: str, detail: str, decision_key=None, task_id=None) -> dict:
        ev = {"seq": len(self.events) + 1, "sim_time": self._tick(), "simulated": True, "event": kind,
              "decision_key": decision_key, "task_id": task_id, "detail": detail}
        self.events.append(ev)
        return ev

    # ------------------------------------------------------------------ submission
    def submit(self, raw, source_label: str = "submission") -> SubmissionResult:
        res = check_record(raw, self.context)
        if res.outcome != ACCEPTED:
            fp = _sha(raw if isinstance(raw, str) else _canonical(raw) if isinstance(raw, dict) else repr(raw))[:16]
            self.rejections.append({"source": source_label, "outcome": res.outcome, "reasons": res.reasons,
                                    "submission_sha256_16": fp})
            self._event(f"intake_{res.outcome}", f"{source_label}: " + "; ".join(res.reasons))
            return SubmissionResult(res.outcome, res.reasons)

        rec, dk = res.record, res.decision_key
        if dk in self.decisions:
            existing = [self.tasks[t] for t in self.decisions[dk]["task_ids"]]
            self.decisions[dk]["submissions"] += 1
            self._event("duplicate_submission", f"{source_label}: decision already received; "
                        f"{len(existing)} existing task(s) returned, none created", dk)
            return SubmissionResult(ACCEPTED, res.reasons + ["Duplicate submission: no new tasks"], dk, True, existing)

        ok = opportunity_key(rec)
        superseded = []
        for odk, d in self.decisions.items():
            if d["opportunity_key"] == ok and not d["superseded_by"]:
                d["superseded_by"] = dk
                for tid in d["task_ids"]:
                    t = self.tasks[tid]
                    if t.status not in TERMINAL:
                        self._set(t, "superseded", "system", f"superseded by newer decision {dk}")
                        superseded.append(tid)
                self._event("decision_superseded", f"{odk} superseded by {dk}", odk)

        sel = rec.get("selected_scenario") or {}
        self.decisions[dk] = {
            "decision_key": dk, "opportunity_key": ok, "source": source_label,
            "chord_status": rec["status"], "review": (rec.get("required_approval") or {}).get("label"),
            "selected_partner": sel.get("partner_id"), "block_reasons": rec["block_reasons"],
            "record_generated_at": rec["generated_at"], "as_of": rec["as_of"],
            "policy_version": rec["policy_version"], "data_snapshot_id": rec["data_snapshot"].get("snapshot_id"),
            "record_sha256": _sha(_canonical(rec)),
            "ai_material_present": rec.get("ai_diagnostic_evaluation") is not None,
            "advisory_actions_not_executed": len(rec.get("validated_advisory_actions") or []),
            "task_ids": [], "submissions": 1, "superseded_by": None,
        }
        self._event("decision_received", f"{source_label}: Chord status {rec['status']}"
                    + (f", {self.decisions[dk]['review']}" if self.decisions[dk]['review'] else
                       f", blocked: {', '.join(rec['block_reasons'])}"), dk)
        if self.decisions[dk]["ai_material_present"] or self.decisions[dk]["advisory_actions_not_executed"]:
            self._event("ai_material_ignored", "AI diagnostic text / advisory actions recorded as data only; "
                        "not used for routing and not executed", dk)

        created = []
        for spec in route(rec):
            created.append(self._create(dk, spec))
        return SubmissionResult(ACCEPTED, res.reasons, dk, False, created, superseded)

    def _create(self, dk: str, spec: TaskSpec) -> Task:
        tid = "tsk-" + _sha(f"{dk}|{spec.action}")[:12]
        status = "waiting" if spec.depends_on else "open"
        now = self._tick()
        t = Task(tid, dk, spec.action, spec.kind, spec.owner, spec.title, spec.reason, status, spec.depends_on,
                 dict(spec.details), now, now, [{"sim_time": now, "status": status, "actor": "tempo", "note": "created"}])
        self.tasks[tid] = t
        self.decisions[dk]["task_ids"].append(tid)
        self.events.append({"seq": len(self.events) + 1, "sim_time": now, "simulated": True, "event": "task_created",
                            "decision_key": dk, "task_id": tid, "detail": f"{spec.owner}: {spec.title} [{status}]"})
        return t

    # ------------------------------------------------------------------ simulated transitions
    def _set(self, t: Task, status: str, actor: str, note: str) -> None:
        now = self._tick()
        t.status, t.updated_sim = status, now
        t.history.append({"sim_time": now, "status": status, "actor": actor, "note": note})
        self.events.append({"seq": len(self.events) + 1, "sim_time": now, "simulated": True,
                            "event": "task_status_changed", "decision_key": t.decision_key, "task_id": t.task_id,
                            "detail": f"{t.owner}: {t.action} -> {status} ({actor}; {note})"})

    def allowed_next(self, task_id: str) -> list[str]:
        t = self.tasks[task_id]
        return sorted(TRANSITIONS[t.kind].get(t.status, set()))

    def transition(self, task_id: str, new_status: str, actor: str = "simulated user") -> Task:
        t = self.tasks.get(task_id)
        if t is None:
            self._event("transition_refused", f"unknown task {task_id}")
            raise TransitionRefused(f"Unknown task {task_id}")
        allowed = TRANSITIONS[t.kind].get(t.status, set())
        if new_status not in allowed or any(w in new_status.lower() for w in FORBIDDEN_WORDS):
            why = ("approval or commercial outcomes are decided only in Chord by a human"
                   if any(w in new_status.lower() for w in FORBIDDEN_WORDS)
                   else f"allowed from {t.status}: {sorted(allowed) or 'none'}")
            self._event("transition_refused", f"{t.action}: {t.status} -> {new_status} refused ({why})",
                        t.decision_key, task_id)
            raise TransitionRefused(f"{t.status} -> {new_status} not permitted: {why}")
        self._set(t, new_status, actor, "simulated action")
        if new_status in PROGRESS_DONE:
            for other in self.tasks.values():
                if (other.decision_key == t.decision_key and other.depends_on == t.action
                        and other.status == "waiting"):
                    self._set(other, "open", "tempo", f"prerequisite {t.action} reached {new_status}")
        return t

    # ------------------------------------------------------------------ export
    def export(self) -> dict:
        return {
            "export_type": "tempo.task_ledger/0.1",
            "simulation": True,
            "notice": "All tasks, transitions and timestamps are simulated. No CRM, email or external system was "
                      "contacted. Tempo cannot approve quotes; review decisions are made by humans in Chord.",
            "external_io_performed": False,
            "chord_context": asdict(self.context),
            "decisions": list(self.decisions.values()),
            "tasks": [asdict(t) for t in self.tasks.values()],
            "rejected_submissions": self.rejections,
            "timeline": self.events,
        }

    def export_json(self) -> str:
        return json.dumps(self.export(), indent=2, ensure_ascii=False)
