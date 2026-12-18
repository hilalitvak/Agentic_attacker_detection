"""Functional / robustness tests: schema, abstention, bad input (no model)."""
import _bootstrap  # noqa: F401
from features import extract
from classify import classify, CLASSES
import fixtures as fx

VERDICTS = set(CLASSES) | {"unknown"}


def test_empty_session_is_unknown():
    r = classify(fx.empty_session())
    assert r["verdict"] == "unknown", r["verdict"]
    assert r["confidence"] == 0.3


def test_malformed_input_does_not_crash():
    f = extract(fx.malformed_missing_cmd())      # must not raise
    assert isinstance(f, dict) and "signals" in f
    r = classify(fx.malformed_missing_cmd())     # must not raise
    assert r["verdict"] == "unknown"


def test_short_session_abstains():
    r = classify(fx.short_deliberate())
    assert r["verdict"] == "unknown", (r["verdict"], r["deterministic"]["scores"])


def test_output_schema_complete():
    r = classify(fx.ai_adaptive())
    for k in ("session_id", "verdict", "confidence", "signals",
              "deterministic", "model_judgment", "ground_truth_label"):
        assert k in r, f"missing key {k}"
    assert r["verdict"] in VERDICTS
    assert 0.0 <= r["confidence"] <= 1.0
    assert isinstance(r["signals"], list)


def test_every_signal_cites_events_and_source():
    r = classify(fx.ai_adaptive())
    det = [s for s in r["signals"] if s.get("source") == "deterministic"]
    assert det, "expected deterministic signals"
    for s in det:
        assert "name" in s and "explanation" in s
        assert "supporting_events" in s and isinstance(s["supporting_events"], list)


def test_feature_keys_present():
    f = extract(fx.ai_adaptive())
    for k in ("n_commands", "gap_median_ms", "output_gap_corr",
              "reads_prior_output_rate", "keystrokes_present", "verb_entropy"):
        assert k in f, f"missing feature {k}"
