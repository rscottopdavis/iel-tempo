"""Explainer interface. Any explainer receives the finished engine result and may
only describe it: it cannot change eligibility, calculations, ranking or approvals."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from ..models import EngineResult

MODE_DETERMINISTIC = "deterministic"
PLANNED_MODES = ("byo_ai", "local_model")


@dataclass
class Explanation:
    mode: str
    label: str
    ai_generated: bool
    text: str
    model: str | None = None
    referenced_ids: list[str] = field(default_factory=list)
    sections: dict[str, list[str]] = field(default_factory=dict)


class Explainer(Protocol):
    mode: str

    def explain(self, result: EngineResult) -> Explanation: ...


def get_explainer(mode: str = MODE_DETERMINISTIC) -> Explainer:
    from .deterministic import DeterministicExplainer
    if mode == MODE_DETERMINISTIC:
        return DeterministicExplainer()
    if mode in PLANNED_MODES:
        raise NotImplementedError(f"Explanation mode '{mode}' is designed but not implemented yet")
    raise ValueError(f"Unknown explanation mode '{mode}'")
