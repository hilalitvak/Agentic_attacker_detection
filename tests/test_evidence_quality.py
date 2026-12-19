"""Evidence-Quality (Stage 1) tests: explicit rules + confidence capping."""
import _bootstrap  # noqa: F401
from classify import classify
from features import extract
from evidence import assess
import fixtures as fx


def _eq(d):
    return assess(extract(d), d)


def test_rich_interactive_is_high():
    eq = _eq(fx.human_typed())
    assert eq["level"] == "high"
    assert eq["dimensions"]["interaction_telemetry"] == "reliable"


def test_trace_only_script_is_medium():
    # no per-command stdout (output coupling not collectable) -> capped at medium
    eq = _eq(fx.script_fast())
    assert eq["level"] == "medium"
    assert eq["dimensions"]["command_output_correlation"] == "not_collectable"


def test_too_few_commands_is_low():
    assert _eq(fx.short_deliberate())["level"] == "low"


def test_empty_is_low_and_caps_confidence():
    r = classify(fx.empty_session())
    assert r["evidence_quality"]["level"] == "low"
    assert r["confidence"] <= 0.4


def test_paste_interaction_flagged_unreliable():
    eq = _eq(fx.paste_block())
    assert eq["dimensions"]["interaction_telemetry"] == "unreliable"
