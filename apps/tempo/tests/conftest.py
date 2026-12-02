import copy
import sys
from pathlib import Path

import pytest

TEMPO_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TEMPO_DIR))

from tempo.chord_bridge import current_context, scenario_record  # noqa: E402


@pytest.fixture(scope="session")
def ctx():
    return current_context()


@pytest.fixture(scope="session")
def _records():
    # Genuine Chord records generated in-process by Chord's own export code (portable across checkouts).
    return {k: scenario_record(k) for k in ("sweden", "austria", "finland")}


@pytest.fixture
def records(_records):
    return copy.deepcopy(_records)
