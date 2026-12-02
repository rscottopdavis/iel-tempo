"""Tempo v0.1 — governed revenue-operations orchestration (simulation only).

Consumes Chord decision records (schema chord.decision_record/0.2) and turns them into simulated internal workflow
tasks. Chord stays authoritative for eligibility, economics and review routing. Tempo never approves a quote, never
changes a Chord record, and performs no external I/O: every task, transition and timestamp is simulated.
"""

from .intake import (ACCEPTED, MALFORMED, STALE, UNSUPPORTED, ChordContext, IntakeResult, check_record,
                     decision_key)
from .ledger import Ledger, TransitionRefused
from .routing import TaskSpec, route

__all__ = ["ACCEPTED", "MALFORMED", "STALE", "UNSUPPORTED", "ChordContext", "IntakeResult", "check_record",
           "decision_key", "Ledger", "TransitionRefused", "TaskSpec", "route"]
TEMPO_VERSION = "tempo/0.1"
