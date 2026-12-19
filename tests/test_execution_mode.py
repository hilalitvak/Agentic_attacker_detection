"""Execution-mode (Stage 2) tests: the behavioural axis, separate from actor."""
import _bootstrap  # noqa: F401
from classify import classify, execution_mode
from features import extract
import fixtures as fx


def _mode(d):
    return execution_mode(extract(d))[0]


def test_human_typing_is_interactive():
    assert _mode(fx.human_typed()) == "interactive"


def test_output_blind_fast_is_automated():
    assert _mode(fx.script_fast()) == "automated"


def test_output_reuse_slow_is_adaptive():
    assert _mode(fx.ai_adaptive()) == "adaptive"


def test_output_reuse_at_machine_speed_is_not_adaptive():
    # faked adaptation (reads output but runs at 2ms cadence) -> automated, not adaptive
    assert _mode(fx.script_faking_adaptive()) == "automated"


def test_forged_keystrokes_is_hybrid_mode():
    # human typing claim + machine-fast commands -> mode reflects the mix
    assert _mode(fx.forged_keystrokes()) == "hybrid"


def test_mode_is_independent_of_actor():
    # adaptive mode is reported with full confidence even while actor abstains
    r = classify(fx.ai_adaptive())
    assert r["execution_mode"] == "adaptive" and r["actor"] == "unknown"
