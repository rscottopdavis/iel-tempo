"""Public Tempo package tests: byte-level compatibility with the live Chord app, session isolation and limits.

Run from the package root: python -m pytest apps/tempo/tests tests_public -q
"""
import dataclasses
import hashlib
import json
import shutil
import sys
import tomllib
from pathlib import Path

import pytest

PKG = Path(__file__).resolve().parents[1]
TEMPO = PKG / "apps" / "tempo"
sys.path.insert(0, str(TEMPO))

from tempo import ACCEPTED, Ledger  # noqa: E402
from tempo.chord_bridge import current_context  # noqa: E402
from tempo.intake import STALE  # noqa: E402

LOCK = json.loads((PKG / "tests_public" / "live_chord_lock.json").read_text(encoding="utf-8"))
FIXTURE_CTX = json.loads((TEMPO / "fixtures" / "manifest.json").read_text(encoding="utf-8"))["chord_context"]


def live_download(inputs: dict, selected=None, rationale=None, data_dir=None, policy_path=None) -> str:
    """Decision-record JSON exactly as the Chord app's 'Download decision record (JSON)' button produces it."""
    from chord.config import DATA_DIR, POLICY_PATH
    from chord.data_loader import load_dataset
    from chord.engine import evaluate_opportunity
    from chord.explain import get_explainer
    from chord.policy import load_policy
    from chord.presentation import decision_record_download
    ds, pol = load_dataset(data_dir or DATA_DIR), load_policy(policy_path or POLICY_PATH)
    result = evaluate_opportunity(inputs, ds, pol, as_of=pol.as_of, selected_partner_id=selected,
                                  selection_rationale=rationale)
    return decision_record_download(result, get_explainer().explain(result))[1]


def test_vendored_chord_is_byte_identical_to_live_deployment():
    for rel, digest in LOCK["files"].items():
        assert hashlib.sha256((PKG / rel).read_bytes()).hexdigest() == digest, rel
    assert b"\r\n" in (PKG / "policies" / "commercial_policy.json").read_bytes()   # live bytes are CRLF


def test_chord_context_equals_live_context():
    ctx = current_context()
    assert dataclasses.asdict(ctx) == FIXTURE_CTX
    assert ctx.policy_version == "commercial_policy@2026-11-24+sha256:94c7cac8ee41"


def test_committed_fixtures_accepted_not_stale():
    L = Ledger(current_context())
    for k in ("sweden", "austria", "finland"):
        assert L.submit((TEMPO / "fixtures" / f"{k}.json").read_text(encoding="utf-8"), k).outcome == ACCEPTED


@pytest.mark.parametrize("case", ["sweden", "austria", "finland", "austria_human_selected_P005"])
def test_records_downloaded_from_live_chord_code_path_are_accepted(case):
    from chord.scenarios import SCENARIOS_BY_KEY
    key = case.split("_")[0]
    kw = {"selected": "P005", "rationale": "Customer prefers the partner with the stronger local team."} \
        if case.endswith("P005") else {}
    raw = live_download(dict(SCENARIOS_BY_KEY[key].inputs), **kw)
    res = Ledger(current_context()).submit(raw, f"live:{case}")
    assert res.outcome == ACCEPTED, res


def test_negative_control_lf_converted_chord_files_make_records_stale(tmp_path):
    """A Chord deployed from LF-converted bytes would export records Tempo must reject as stale."""
    from chord.scenarios import SCENARIOS_BY_KEY
    (tmp_path / "data").mkdir()
    for f in (PKG / "data").glob("*.csv"):
        (tmp_path / "data" / f.name).write_bytes(f.read_bytes().replace(b"\r\n", b"\n"))
    pol = tmp_path / "commercial_policy.json"
    pol.write_bytes((PKG / "policies" / "commercial_policy.json").read_bytes().replace(b"\r\n", b"\n"))
    raw = live_download(dict(SCENARIOS_BY_KEY["austria"].inputs), data_dir=tmp_path / "data", policy_path=pol)
    assert Ledger(current_context()).submit(raw, "lf-control").outcome == STALE


def test_shared_cached_context_is_immutable():
    ctx = current_context()
    with pytest.raises(dataclasses.FrozenInstanceError):
        ctx.policy_version = "tampered"


def _app():
    from streamlit.testing.v1 import AppTest
    return AppTest.from_file(str(TEMPO / "tempo_app.py"), default_timeout=60).run()


def test_two_visitor_sessions_never_share_a_ledger():
    a, b = _app(), _app()
    assert not a.exception and not b.exception
    a.button(key="fx-sweden").click().run()
    a.button(key="fx-austria").click().run()
    b.run()
    tasks_a = a.session_state["ledger"].export()["tasks"]
    tasks_b = b.session_state["ledger"].export()["tasks"]
    assert len(tasks_a) >= 2 and tasks_b == []
    assert a.session_state["ledger"] is not b.session_state["ledger"]


def test_reset_clears_only_the_visitors_own_session():
    a, b = _app(), _app()
    a.button(key="fx-sweden").click().run()
    b.button(key="fx-finland").click().run()
    reset = [x for x in a.button if x.label == "Reset simulation"][0]
    reset.click().run()
    assert a.session_state["ledger"].export()["tasks"] == []
    assert b.session_state["ledger"].export()["tasks"] != []


def test_hosting_limits_and_line_endings_configured():
    cfg = tomllib.loads((PKG / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert cfg["server"]["maxUploadSize"] == 1 and cfg["browser"]["gatherUsageStats"] is False
    assert "* -text" in (PKG / ".gitattributes").read_text(encoding="utf-8")


def test_package_contains_no_state_or_private_files():
    for f in PKG.rglob("*"):
        if f.is_file():
            assert f.suffix not in {".db", ".sqlite", ".sqlite3", ".log"} and not f.name.startswith(".env"), f
    assert not (TEMPO / "evidence").exists()
