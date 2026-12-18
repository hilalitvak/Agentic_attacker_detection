"""Classification tests: each behavioural regime -> expected verdict (deterministic)."""
import _bootstrap  # noqa: F401
from classify import classify
import fixtures as fx


def test_keystrokes_mean_human():
    r = classify(fx.human_typed())
    assert r["verdict"] == "human", (r["verdict"], r["deterministic"]["scores"])
    assert r["confidence"] >= 0.8


def test_fast_cadence_means_script():
    r = classify(fx.script_fast())
    assert r["verdict"] == "script", (r["verdict"], r["deterministic"]["scores"])


def test_output_driven_whole_line_means_ai_agent():
    r = classify(fx.ai_adaptive())
    assert r["verdict"] == "ai_agent", (r["verdict"], r["deterministic"]["scores"])


def test_confidence_is_bounded():
    for mk in (fx.human_typed, fx.script_fast, fx.ai_adaptive):
        r = classify(mk())
        assert 0.0 <= r["confidence"] <= 0.95


def test_ground_truth_label_passed_through():
    r = classify(fx.script_fast())
    assert r["ground_truth_label"] == "script"
