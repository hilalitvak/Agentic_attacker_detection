"""Actor-attribution tests (v2): each regime -> expected actor + execution_mode.

Core honesty rule under test: an adaptive, machine-entered session with no provenance
does NOT get attributed to ai_agent - it abstains (`unknown`) while still reporting
execution_mode=adaptive. Only reliable human typing -> human, and output-blind
automation with no interaction telemetry -> script.
"""
import _bootstrap  # noqa: F401
from classify import classify
import fixtures as fx


def test_keystrokes_mean_human():
    r = classify(fx.human_typed())
    assert r["actor"] == "human", (r["actor"], r["execution_mode"], r["reason_for_abstention"])
    assert r["execution_mode"] == "interactive"
    assert r["confidence"] >= 0.8
    assert r["verdict"] == r["actor"]            # backward-compat alias


def test_fast_cadence_means_script():
    r = classify(fx.script_fast())
    assert r["actor"] == "script", (r["actor"], r["execution_mode"])
    assert r["execution_mode"] == "automated"


def test_adaptive_no_provenance_abstains_not_ai():
    # THE headline change: adaptive behaviour alone is NOT proof of an AI agent.
    r = classify(fx.ai_adaptive())
    assert r["execution_mode"] == "adaptive", r["execution_mode"]
    assert r["actor"] == "unknown", (r["actor"], r["basis"])
    assert r["reason_for_abstention"]
    assert any("provenance" in m for m in r["missing_evidence"])


def test_confidence_is_bounded_and_not_probability():
    for mk in (fx.human_typed, fx.script_fast, fx.ai_adaptive):
        r = classify(mk())
        assert 0.0 <= r["confidence"] <= 0.95
    assert classify(fx.ai_adaptive())["score_type"] == "separation_score_not_probability"


def test_ground_truth_label_passed_through():
    assert classify(fx.script_fast())["ground_truth_label"] == "script"
