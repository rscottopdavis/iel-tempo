"""Read-only bridge to Chord: current context and genuine decision records produced by Chord's own code.

Uses only Chord's public functions (load_dataset, load_policy, evaluate_opportunity, build_decision_record and the
deterministic explainer) — the same path the Chord app uses for its JSON download. Nothing in Chord is modified.
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from chord.config import DATA_DIR, POLICY_PATH  # noqa: E402
from chord.data_loader import load_dataset  # noqa: E402
from chord.decision_record import build_decision_record  # noqa: E402
from chord.engine import evaluate_opportunity  # noqa: E402
from chord.explain import get_explainer  # noqa: E402
from chord.policy import load_policy  # noqa: E402
from chord.scenarios import SCENARIOS_BY_KEY  # noqa: E402

from .intake import ChordContext  # noqa: E402

FIXTURE_TIME = datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc)  # fixed so fixtures are reproducible


def load_chord():
    return load_dataset(DATA_DIR), load_policy(POLICY_PATH)


def current_context() -> ChordContext:
    dataset, policy = load_chord()
    return ChordContext(policy.as_of.isoformat(), policy.version, dataset.snapshot["snapshot_id"])


def chord_record(inputs: dict, selected_partner_id: str | None = None, rationale: str | None = None,
                 generated_at: datetime = FIXTURE_TIME) -> dict:
    """A genuine Chord decision record for arbitrary inputs (same code path as the app's JSON download)."""
    dataset, policy = load_chord()
    result = evaluate_opportunity(inputs, dataset, policy, as_of=policy.as_of, selected_partner_id=selected_partner_id,
                                  selection_rationale=rationale)
    return build_decision_record(result, get_explainer().explain(result), generated_at)


def scenario_record(key: str, **kw) -> dict:
    return chord_record(dict(SCENARIOS_BY_KEY[key].inputs), **kw)
